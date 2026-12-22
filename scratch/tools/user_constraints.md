# 用户约束原话索引（只取 role=user）

## [Q3] jsonl-line 7  (命中: Sandbox)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\web\src\hooks\useEnterpriseAuthMode.test.tsx
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Monday, November 23, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
【阶段 3：Worker 装配与 verdict 闭环】
1. 装配 Worker 入口（WorkerLoop + HostSandboxController +
   ManagedDockerExecutor），可作为独立进程启动。
2. verdict 解析：复用现有流程中已有的 results.xml 解析与判定逻辑，
   抽成共享模块，不得写第二份。
3. 验收：一次企业作业从提交到 PASSED，results.xml 被解析并落库，
   沙箱 --network=none；故意不产出 results.xml 时状态不是 PASSED；
   同一设计在原有流程与企业流程下判定一致（测试断言）。
前提：阶段 3 验收未通过则不得进入阶段 4。
</user_query>
```

## [Q4] jsonl-line 8  (命中: Sandbox)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\web\src\hooks\useEnterpriseAuthMode.test.tsx
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Monday, November 23, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
【阶段 3：Worker 装配与 verdict 闭环】
1. 装配 Worker 入口（WorkerLoop + HostSandboxController +
   ManagedDockerExecutor），可作为独立进程启动。
2. verdict 解析：复用现有流程中已有的 results.xml 解析与判定逻辑，
   抽成共享模块，不得写第二份。
3. 验收：一次企业作业从提交到 PASSED，results.xml 被解析并落库，
   沙箱 --network=none；故意不产出 results.xml 时状态不是 PASSED；
   同一设计在原有流程与企业流程下判定一致（测试断言）。
前提：阶段 3 验收未通过则不得进入阶段 4。
</user_query>
```

## [Q6] jsonl-line 14  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
### 受管容器执行不得依赖宿主超时与自动删除来收口
- memoryId: `82bf172e-b8db-41fc-aeb5-f31809a02890` | category: common_pitfalls_experience | usage_scenario: 实现或修改沙箱容器生命周期与清理逻辑,排查作业超时后仍被写入或配额未释放,为受管 docker 命令扩展白名单 | keywords: 受管容器取证顺序,fencing token 条件写回,配额行缺失超卖,docker create 白名单扩展,resource lease 释放 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove ordering and fencing-conditioned write-back. Applies to chipdesign-agent 的 v3 受管执行链（app/sandbox、app/scheduling、app/runtime/whitelist.py）；不适用于纯 local 后端一次性子进程执行与 tests/integration 下的历史 docker run 断言口径。
[Past failure in this project — ignoring it may repeat the mistake; the environment may have changed, so judge applicability against the current task and treat as reference only.]

### Docker 沙箱真实容器验证与逃逸负例测试闭环
- memoryId: `8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62` | category: task_summary_experience | usage_scenario: 复现或扩展 EDA 沙箱的容器级安全验证,排查 docker 隔离测试变红的原因,评估沙箱资源限制与超时是否真实生效 | keywords: 真实容器验证,逃逸负例测试,只读 bind 挂载,pids-limit 与 OOM,Docker daemon 掉线,pytest docker 标记 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` 
```

## [Q7] jsonl-line 16  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
### RTL Canvas 企业平台扩展 A–F 六批实施归档
- memoryId: `ea69e934-f235-44ce-af48-60008150ce3d` | category: task_summary_experience | usage_scenario: 续接企业平台扩展后续批次或返工,统一测试授权后定位待验证范围,排查 v3 鉴权调度沙箱画布接线 | keywords: v3 企业 API,OIDC PKCE 会话,持久队列 fencing,Host Sandbox Controller,Canvas 锚点 patch | project: c:\Users\aw\IdeaProjects\chipdesign-agent
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvas
```

## [Q9] jsonl-line 20  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
### 平台整改阶段每阶段自动跑测试与验收，无需逐次授权
- memoryId: `63995ab3-d5e8-465f-ad71-a32a8609fc58` | category: user_behavior | keywords: platform overhaul workflow,per-phase tests,phase acceptance,autonomous execution,destructive git ban
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。

### 停掉疑似卡死pytest并诊断产物检索页空白成因
- memoryId: `63ae5cfc-e829-45bb-a96c-d04b9330c809` | category: task_summary_experience | usage_scenario: 复核产物检索页空白或接口404的定界路径,判断长时间运行的测试是真卡死还是慢I/O,续接前端六项适配的真实完成度盘点 | keywords: 跨run产物检索404,后端未重启加载新路由,storage local 存储模式,9p慢IO非死锁,tail掩盖退出码,沙箱kill需跳出权限 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
## Task description
- Core requirement: 用户依次要求 (1) "先停掉"疑似卡死的全量 pytest；(2) 把沙箱内 wsl kill 报 E_ACCESSDENIED 的判定写进开发文档；(3) 确认前端六项适配是否可用；(4) 回答"网页里 runs 有内容而 artifacts 没有，是持久化没适配还是数据没存进去"。
- Task background: 上一轮交付了 GET /v2/artifacts 跨 run 检索与前端 ArtifactsPage，只做过 typecheck/test/build，从未真实浏览器联调；全量 pytest 在 WSL 侧长时间无输出，PROGRESS.md 已写下"未取得结论、卡在 9p"的判断。

## Execution process
1. 终止进程：首条 `wsl -e bash -lc 'kill -TERM ...'` 在沙箱内返回 Wsl/Service/CreateInstance/E_ACCESSDENIED；同形态只读 ps 命令此前成功，据此判定为沙箱受限令牌而非 WSL 故障，按 required_permissions=all 重跑同一条命令后终止成功。
2. 核实结果用无管道形式 `pgrep -a -f "pytest"`，输出只剩命令自身 bash（自匹配假象），确认 PID 4403/4397/5004/5003 已全部退出、无残留。
3. 推翻原判断：终端此时吐出完整汇总 `3 failed, 1069 passed, 6 deselected, 7 errors in 1286.26s (0:21:26)`——pytest 并非死锁而是 /mnt/c 上 9p 慢 I/O；SIGTERM 前汇总已生成，故计数可信。
4. 失败归因：7 ERROR 来自 tests/integration/test_docker_isolation.py 的 module 级 plan fixture 按设计抛 InfrastructureFault（镜像缺失/daemon 不可达）；3 FAILED 为 test_coverage_real.py 与 test_fifo_simulation.py 因 EDA_DOCKER_IMAGE 未配置走 fail-closed；README 故障排查已登记该现象为预期行为而非回归。另发现退出码显示 0 是被 `| tail -30` 掩盖，conftest 本应收口为 69。
5. PROGRESS.md 修正：删去"未取得结论/卡在环境层"表述，改为记录真实汇总，并把 wchan=p9_client_rpc 只能证明等待 9p 读写、不能证明死锁写成一行教训；同时软化对 fixture 分支的推测性描述。
6. README.md 文档化：在故障排查表紧邻 PowerShell/WSL 引号条目处新增一行，明确区分三件事——只读能跑而 kill 不能跑差别在沙箱令牌能否创建 WSL 实例；报错不代表目标进程仍存活（命令根本没执行）；核实必须另起只读查询。
7. 前端适配核查（只读，经子代理）：partial 徽标与 base run 链接、需求克隆后可编辑但结构化 Specification 仍不可直接编辑、EDA 单阶段勾选、多文件 RTL 仅显式禁用内联编辑而非支持、Artifacts 检索页存在但范围限最近 N 个 run、失败页只做信号文本匹配非精确行号。
8. 产物页空白定界：对运行中的 8000 服务做只读探测——/v2/runs 返回 200 且 4 个 run；某 run 的 /v2/runs/{id}/artifacts 返回 200 且 21 个产物；新增的 /v2/artifacts 返回 **404**；/v2/health 显示存储模式为 local。结论：数据已落本地盘，不是持久化缺口，而是后端进程仍是改造前的老代码未重启加载新路由；MySQL/MinIO 未启用是与 404 无关的另一件事。

## Related files
- /README.md — 故障排查表新增沙箱 WSL E_ACCESSDENIED 判定行
- /PROGRESS.md — 按真实 pytest 汇总裁决修正"未取得结论"段落

## Notes
- 长耗时测试的"卡住"结论必须在拿到终端最终输出后再裁决：wchan 显示 p9_client_rpc 加低 CPU 只说明在等 9p I/O，据此写"未取得结论"会污染进度记录并误导下一轮。
- 通过 `| tail` 观察 pytest 会吞掉真实退出码，收口类结论不能引用被管道包装后的 exit status。
- 界面"某列表为空"要先分层定界（端点是否存在 → 数据是否落盘 → 索引是否不回退），本轮实测直接把候选压缩到"服务未重启"，避免了误查 MySQL/MinIO 配置。
- 终止进程属受保护操作，本次由用户明确要求后才执行，并在执行前说明了副作用对象。

## Task overview
completed：四个诉求全部闭环——进程确已停止且无残留；pytest 真相是跑完（1069 passed / 3 failed / 7 errors，全为 Docker 环境性用例，README 已登记为预期）；PROGRESS.md 误判已按真实汇总改写；E_ACCESSDENIED 判定已写入 README 故障排查表；产物页空白的根因定位为运行中后端未加载新增 /v2/artifacts 端点（404），数据本身已在本地 FS 完整可取。仍未做且有明确边界：后端尚未重启验证新端点、新页面缺真实浏览器截图、Specification 直接编辑与多文件 RTL 编辑仍是真实缺口、未 git commit。
[Memory source: session 1e4db577-8e94-450f-bc58-49ff22f30d6c. Locate via Glob (path: C:\Users\aw, pattern: **/conversation-history/1e4db577/1e4db577.jsonl), then Read/Grep it.]
[This memory is a historical execution record and may be outdated — 
```

## [Q10] jsonl-line 22  (命中: 不动, Canvas)
```text
<system-reminder>
The current system time is Monday, November 23, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>


<command-message>canvas</command-message>
<command-name>/canvas</command-name>
<command-args>【阶段 4：收敛（数据、鉴权、投影）】
4a 对照文档：docs/convergence-plan.md——两套 run 记录与平台表的字段对照
   （同义/冲突/单侧字段）、统一模型、历史运行映射规则、产物引用关系
   （只迁移元数据，MinIO 对象不动）、各阶段开关与回滚点、不推荐合并的部分。
4b 鉴权统一：已在阶段 2 完成的部分不重复，只补齐接口层遗漏。
4c 运行记录与数据表合并：新结构落库（新增表/列，旧表保留）；
   新提交的运行双写并有对账任务；历史运行迁移按"自动闸门"执行；
   读路径由开关控制：先读新结构并与旧结构比对，不一致记录并回退旧读，
   稳定后默认读新结构；回滚脚本实测通过。
4d 运行轨迹投影统一：统一到后端计算，前端只渲染；
   前端旧投影实现保留在开关之后；结构诚实边界不变；
   executable 仅在企业模式且服务端校验通过时为 true；
   同一历史运行新旧实现投影一致（逐节点对比测试）。
   设计画布（ 编辑器）不在合并范围，保持独立。
4e 输出 docs/convergence-report.md：各阶段对账结果、开关状态、
   仍保留的旧结构清单与建议清理条件（本轮不清理）。
验收：历史运行迁移后逐条对账一致；开关切换前后页面数据一致；
回滚后行为与迁移前一致；既有测试全绿。</command-args>

Base directory for this skill: .\builtin:builtin_skills\canvas

You are helping the user create or update a `.canvas.tsx` artifact.

A `.canvas.tsx` file is a React component compiled by Sucrase and rendered in real time inside the IDE Canvas preview beside the chat.

## When to use Canvas

Use Canvas when the deliverable is a standalone visual artifact the user benefits from viewing outside the chat:

- Quantitative analysis, metrics, billing, or operational breakdowns
- Security audits, architecture reviews, and categorized findings
- Tables, timelines, charts, diagrams, dashboards, or interactive explorations
- Data from tools where the visualized data is the final deliverable

Do not create a Canvas when the user only needs a short answer, a direct code edit, a PR, an email reply, or work in a specific existing tool.

## File rules

- The file extension must be `.canvas.tsx`.
- Import only from `qoder/canvas`. Do not import npm packages, relative files, Node built-ins, or browser-only globals that require external assets.
- Default-export the top-level React component.
- Embed all display data inline. Do not use `fetch()`, network calls, or runtime file reads.
- Create exactly one `.canvas.tsx` file per canvas. Do not create helper files.
- The runtime reminder provides `Target canvas directory: <absolute path>`. New canvases must be written directly in that directory as `<descriptive-kebab-name>.canvas.tsx`.
- The target directory is project-scoped and should look like `~/.qoder/projects/<encoded-workspace>/canvases`, for example `~/.qoder/projects/-Users-<user>-example/canvases` for `/Users/<user>/example`. The host derives `<encoded-workspace>` by replacing workspace path separators with `-`; always use the exact target directory from the runtime reminder when present.
- Do not create canvas files in the repository or workspace directory unless the user explicitly gives an existing `.canvas.tsx` path to edit.
- Canvas state sidecars live beside the canvas as `<name>.canvas.data.json`; do not hand-create or move sidecars unless preserving an existing state file.
- Return the absolute path of the created or updated `.canvas.tsx` file.

## SDK discovery

Prefer built-in `qoder/canvas` components when they preserve the intended appearance or provide Canvas-specific
behavior. If SDK primitives would materially change a user-provided style, use native JSX and scoped CSS instead. The
public API is declared in TypeScript declaration files under `~/.qoder/canvas/sdk/`.

1. Start with `~/.qoder/canvas/sdk/index.d.ts`.
2. Follow its re-exports to the exact `.d.ts` files you need, such as `ui-primitives.d.ts`, `hooks.d.ts`, or chart/form declarations.
3. Only `.d.ts` files are shipped in this SDK directory. Do not try to read `.js`, `.ts`, `.tsx`, `.jsx`, or `package.json` there.
4. If unsure what exists, list `~/.qoder/canvas/sdk/` before guessing filenames.

Referencing a missing export is the most common Canvas runtime failure. Confirm exports against declarations before using them.

## Recipes

For scenario-driven canvases, 
```

## [Q14] jsonl-line 26  (命中: 不动, Canvas)
```text
<system-reminder>
The current system time is Monday, November 23, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
【阶段 9：设计画布（已完成，仅做回归核对，不重做）】
画布已实现并经我确认，本阶段只做核对，不得重写或重构。
1. 读取 progress.md 与代码，逐项核对下列能力是否存在，
   写入 docs/canvas-regression.md（存在/缺失/部分，附代码位置或测试名）：
   全屏与返回控制台/Esc；Delete 与右键菜单与工具条删除；撤销重做；
   拖线预览；缩放平移与端口命中；IndexedDB 草稿与写入失败警示；
   AI 建议面板（未选中入口、选中后上下文与快捷问题）；
   初始适配与块名完整；引脚与端口名；总线位宽与连接点；
   选中联动高亮；深浅主题切换；Ctrl+K 命令面板；基准测试结果。
2. 运行画布相关的自动化测试与构建，记录结果。
3. 缺失或部分的项：只做最小修复；若修复需要改动超过约 300 行，
   记入 progress.md 的"遗留项"，不展开重构。
4. 保留的约束：绘图仅存浏览器、不上传、不执行；结构诚实边界不变；
   run 详情中的只读视图称"运行轨迹"，"RTL Canvas"仅指设计画布；
   定位写"RTL 架构框图编辑器 / AI 评审辅助"，不宣称"原理图工具/EDA 工具"；
   @xyflow/react 不动并记录"待移除"。
5. 把画布已有的设计令牌文件、主题切换机制、图标库、命令面板的位置与用法
   写入 docs/design-tokens.md（若已有则补充），供阶段 6 和 7 复用。
   注意：此项应在阶段 6 开始之前完成，若阶段顺序导致尚未执行，
   请先单独执行本条再进入阶段 6。
</user_query>
```

## [Q17] jsonl-line 29  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_interject
content: Recall triggered by user interjection during agent execution; may contain supplementary instructions

## Retrieved
### Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定
- memoryId: `443d3d26-7f27-499a-aa6b-afd8780f1925` | category: project_architecture | usage_scenario: 实现或替换 ArtifactStore 后端时,Phase 7 持久化设计与验收时,评审存储改动是否越界时 | keywords: Artifact metadata MySQL,MinIO object storage,waveform persistence,storage layering,ArtifactStore backend | project: c:\Users\aw\IdeaProjects\chipdesign-agent
用户要求 Artifact 元信息落 MySQL，文件字节（含 VCD 波形）落 MinIO，不把大文件作为数据库 BLOB。当前源码已实现 app/persistence/artifact_index.py 的 MySQLArtifactIndex、app/storage/minio_backend.py 的 MinioArtifactBackend，以及 app/storage/factory.py 的配置装配；CDA_STORAGE_BACKEND 支持 local 与 minio+mysql。远程模式中 MinIO 保存权威字节，MySQL 保存版本、checksum、类型、大小和对象键，本地目录作为工作缓存。远程配置缺失或不可连接时 fail-closed，不静默退回本地。此接线仅表示 Artifact 分层已实现；app/api/v2/store.py 的运行状态仍使用 SQLite，不代表用户、项目或运行记录已迁移到 MySQL。本次核对为源码阅读，不代表当时服务在线状态。

### Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描
- memoryId: `0cf06dbd-7c20-4311-a123-cad7e51c9acc` | category: project_architecture | usage_scenario: 排查产物列表为空或 artifact_count 归零需从 MinIO 重建索引,修改 put_bytes 并发逻辑或版本分配策略,评估存储后端切换对前端取数路径的影响 | keywords: rebuild_index,meta.json,ER_DUP_ENTRY,put_bytes,versions不回退,per-key锁分桶 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
本条是《Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定》的实现机制补充（约定本身以该条为准，此处不复述分层结论与 fail-closed 策略）：

1. **rebuild_index 机制**：MySQL 表可随时丢弃并从 MinIO 重建。每个版本目录下存有 `meta.json`（`<run_id>/<name>/vNNNN/meta.json`），配合 `MinioArtifactBackend.list_prefix()` + `ArtifactStore.rebuild_index(run_id)` 完成无损恢复；Protocol 中 `list_prefix` 为可选能力，未实现时 rebuild 返回明确 ConfigurationError。

2. **写入路径 put_bytes()**：版本分配(`_allocate_version` 起点取 max(本地最大序号, 索引最大序号)，由 `Path.mkdir()` 原子竞争做跨进程仲裁)→ `_guard_indexed_version` 预检 → 本地内容+meta.json → MinIO 内容+meta.json → `MySQLArtifactIndex.record()` 幂等登记（仅 ER_DUP_ENTRY=1062 回查 checksum，一致视为重放、不一致抛 ArtifactIntegrityError）。写锁粒度为 per-(run_id, name) 分桶。

3. **读取反直觉点**：`versions()` / `manifest()` 直接返回 MySQL 结果、**不回退本地文件系统扫描**。若历史运行未迁移至 MySQL，即使 MinIO 有数据，API 仍返回空列表（前端显示"运行成功但零产物"），必须靠 rebuild 入口恢复——而该入口目前无公开 API/CLI/Make 目标。

4. **范围边界**：用户明确否决了 project_files/snapshots/verification_tasks 跨 run 输入复用表（docs/mysql-schema-draft.md 顶部标注"已否决"），中间产物不建独立检索维度，只靠 run_id 前缀列举。
[This memory was created recently and may be too specific — verify it fits the current scenario.]

### MySQL+MinIO 持久化下 Artifact 存储层可靠性改造
- memoryId: `9c071def-d044-4a66-b5c4-ddd29ffc593a` | category: task_summary_experience | usage_scenario: 继续 MySQL+MinIO 持久化侧改造或统一验证,排查产物列表为空或版本号冲突,评估 artifact 索引耦合与写入路径改动 | keywords: MySQL MinIO 存储层改造,幂等登记与索引重建,per-key 锁分桶,artifact 契约前端核查,端到端交付原则 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
## Task description
- Core requirement: 用户确认坚持 MySQL + MinIO 持久化方案后，要求先规划该模式下的架构、再执行改进现有问题，且明确"先不要测试"；最后追问"前端适配了吗"。
- Task background: `app/storage/artifact_store.py` 的 `put_bytes()` 在单把全局 `threading.Lock` 内依次做 本地写 → MinIO put → MySQL `record()`；`record()` 用裸 INSERT，撞 `PRIMARY KEY (run_id,name,version)` 即抛 `ArtifactIntegrityError` 使整个 run 失败；`meta.json` 只落本地导致索引无法从 MinIO 重建。同时用户确立产品原则"端到端，中间产物不重要，只要最终交付结果"，直接否决了此前草案中的 11 张项目/快照表。

## Execution process
1. 架构判据定调：MinIO = 字节权威副本，MySQL = 可重建的物化视图，本地目录 = 可删缓存；判据一句话"索引必须能只凭 MinIO 重建"。
2. `app/persistence/artifact_index.py`：新增 `DUPLICATE_ENTRY = 1062`；`record()` 改为只对重复键错误回查已有行比对 checksum（一致视为幂等重放返回，不一致才抛 `ArtifactIntegrityError`），其它 `IntegrityError` 仍映射 `StorageBackendError`；不依赖 `cursor.rowcount`（`CLIENT_FOUND_ROWS` 会失真）；模块文档由"只增不删"改为"幂等登记 + 物化视图"。
3. `app/storage/artifact_store.py`：① 全局锁改 per-`(run_id, name)` 分桶（`_locks` + `_locks_guard`）；② 新增 `_guard_indexed_version()` 写入前索引预检（用 `getattr` 探测可
```

## [Q18] jsonl-line 31  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
### 平台整改阶段每阶段自动跑测试与验收，无需逐次授权
- memoryId: `63995ab3-d5e8-465f-ad71-a32a8609fc58` | category: user_behavior | keywords: platform overhaul workflow,per-phase tests,phase acceptance,autonomous execution,destructive git ban
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。

### RTL Canvas 画布与动态注册表的目标功能定义
- memoryId: `585ba5ec-f845-4680-879e-5db39d0b01ee` | category: project_introduction | usage_scenario: 设计 Canvas 画布组件与节点状态模型,实现注册表条目模型与能力路由匹配,接入商业或开源 EDA 工具适配层 | keywords: 画布节点锚点,能力槽位路由,工具来源徽章,rerun_from_node,MCP 协议网关 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。

</system-reminder>
```

## [Q19] jsonl-line 33  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
### WSL环境与工具链及后端启动CORS配置
- memoryId: `0634e532-4e9b-4e92-86d4-5bec1bca7b21` | category: project_environment_configuration | usage_scenario: 部署或调试项目时确认WSL权限与虚拟环境路径,重启后端API时确定启动环境与CORS变量注入方式,排查全量pytest长时间无输出是否为真死锁 | keywords: WSL Ubuntu,sudo需密码,~/.venvs/cda,CHIPDESIGN_V2_CORS_ORIGINS,CHIPDESIGN_ENV_FILE,9p慢IO | project: c:\Users\aw\IdeaProjects\chipdesign-agent
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。

## 后端启动与 CORS 配置
uvicorn 启动时需通过**进程环境变量**传入 CHIPDESIGN_V2_CORS_ORIGINS 来配置跨域白名单（如 http://localhost:5173）；仓库根目录的 .env 不会被加载，因为 CHIPDESIGN_ENV_FILE 指向仓库之外的配置文件。排查前端跨域失败时先确认该变量是否随进程注入，而不是改 .env。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成（/v2/viewers、POST /v2/runs/{id}/waveform/open、app/tools/eda/viewer.py、scripts/install_viewer.sh）已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正常慢 I/O（进程 wchan 可见 p9_client_rpc），不能据此判定死锁；判断前先看终端是否已吐出完整汇总行。
- 标记为有风险的 wsl 命令在 IDE 沙箱内会返回 Wsl/Service/CreateInstance/E_ACCESSDENIED，而同形态只读命令成功，这是沙箱令牌限制而非 WSL 故障。
[This memory was created recently and may be too specific — verify it fits the current scenario.]

### 前后端本地启动命令与环境变量
- memoryId: `386a7461-3c80-4346-9bb0-11ab93bf149f` | category: project_environment_configuration | usage_scenario: 本地启动前后端服务进行联调或实测时,排查跨域(CORS)或端口占用导致的连接失败时,前端报 Failed to fetch 需定位后端未起或端口冲突时 | keywords: workflow_v2.py,CORS_ORIGINS,npm run dev,端口8000被Docker占用,VITE_API_BASE_URL,python解释器缺失fastapi | project: c:\Users\aw\IdeaProjects\chipdesign-agent
项目后端服务通过 `python scratch/tools/workflow_v2.py serve --host 127.0.0.1 --port 8000` 启动，需设置进程环境变量 `CHIPDESIGN_V2_CORS_ORIGINS="http://127.0.0.1:5173,http://localhost:5173"`（写进 .env 不生效，见 LLM 环境变量记忆）；前端开发服务器在 web/ 目录用 `npm run dev` 启动，默认监听 5173。

本地联调两个易踩前提（本轮实测）：
1. **端口占用**：8000 常被 Docker Desktop 的 com.docker.backend.exe 占用，此时前端 fetch 会命中 Docker 返回 404 / Failed to fetch，并非 v2 服务异常；先 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 查占用方，必要时把后端换到 8010 等空闲端口并用 `VITE_API_BASE_URL=http://127.0.0.1:8010 npm run dev` 让前端指向它。
2. **Python 环境**：Windows 侧 `python` 可能是应用商店占位符（exit 1 无输出），WSL 系统 python3 可能缺 fastapi/uvicorn；起后端前先确认有装依赖的解释器，否则根路径控制台会因连不上 API 报错。Canvas 的 /schematic.html、/bench.html 等纯前端页不依赖后端，可单独查看。
[This memory was created recently and may be too specific — verify it fits the current scenario.]

</system-reminder>
```

## [Q27] jsonl-line 47  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
### 平台整改阶段每阶段自动跑测试与验收，无需逐次授权
- memoryId: `63995ab3-d5e8-465f-ad71-a32a8609fc58` | category: user_behavior | keywords: platform overhaul workflow,per-phase tests,phase acceptance,autonomous execution,destructive git ban
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。

### RTL Canvas 企业平台扩展 A–F 六批实施归档
- memoryId: `ea69e934-f235-44ce-af48-60008150ce3d` | category: task_summary_experience | usage_scenario: 续接企业平台扩展后续批次或返工,统一测试授权后定位待验证范围,排查 v3 鉴权调度沙箱画布接线 | keywords: v3 企业 API,OIDC PKCE 会话,持久队列 fencing,Host Sandbox Controller,Canvas 锚点 patch | project: c:\Users\aw\IdeaProjects\chipdesign-agent
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自
```

## [Q29] jsonl-line 50  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
### 持久化环境变量接线状态：CDA_MYSQL_* 与 CDA_MINIO_*
- memoryId: `5278f61b-ac6c-42a2-9958-d1483d8d8bc4` | category: project_environment_configuration | usage_scenario: 排查 MySQL/MinIO 配置是否生效,评估产物存储后端切换影响面,判断 Phase 7 持久化需求已有实现 | keywords: CDA_MYSQL_HOST,CDA_MINIO_ENDPOINT,CDA_STORAGE_BACKEND,StorageSettings.from_env,fail-closed 回退禁止 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
chipdesign-agent 的产物存储分层**已经接线**：`.env.example` 里的 `MYSQL_DSN` / `MINIO_ENDPOINT` 这类名字没有被读取，真正生效的是另一组变量 `CDA_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE/TABLE` 与 `CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/BUCKET/SECURE`，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配，`CDA_STORAGE_BACKEND` 取 `local`（默认）或 `minio+mysql`；对应实现是 `app/persistence/artifact_index.py`（MySQLArtifactIndex，表 `artifacts`，主键 run_id/name/version）、`app/storage/minio_backend.py`（MinioArtifactBackend，字节权威副本）、`docker/storage.compose.yml`（mysql:8.4 + MinIO，端口只绑 127.0.0.1）。远程配置缺失或连不上时 fail-closed，不静默退回本地。

仍然成立的边界：v2 运行状态库依旧是 SQLite（`CHIPDESIGN_V2_STATE_DB`，默认 `runs/v2/api.sqlite3`），用户/项目/权限均未落 MySQL；`CHIPDESIGN_ARTIFACTS_DIR` 只是工作缓存目录。排查持久化问题时应先确认查的是哪一组变量、以及 `CDA_STORAGE_BACKEND` 的实际取值，不要凭 `.env.example` 里某个变量名未被读取就断定"未接线"。具体写入/重建机制见《Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描》。
[This memory was created recently and may be too specific — verify it fits the current scenario.]

### v2 工作流指纹漂移边界与 StageStatus 枚举约束_1
- memoryId: `c62f3f26-d014-4373-b321-f1ce5c8fc1eb` | category: project_architecture | usage_scenario: 向 app/workflow/v2 新增模块前判断接线点,实现未安装或许可证类失败的状态映射,决定生成 RTL 的落盘位置与传参形式 | keywords: verification_digest 漂移,_snapshot_files 导入闭包,StageStatus 枚举,simulation.mk VERILOG_SOURCES,scratch 候选 RTL | project: c:\Users\aw\IdeaProjects\chipdesign-agent
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。

### RunWorkspace 唯一落盘根与 SBY 原生状态只读
- memoryId: `3a38fac5-068f-4e2e-bf40-090f4225e466` | category: project_architecture | usage_scenario: 新增 EDA 工具接入时决定产物落盘位置,实现或修改形式化任务的状态判定,排查仿真产物互相污染 | keywords: RunWorkspace 单一落盘根,sim_build 缓存键 build-key.json,with_mounts writable 实参,sby status 只读原生文件,failure_context 采集时机 | project: c:\Users\aw\IdeaProjects\chipdesign-agent
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`
```

## [Q39] jsonl-line 79  (命中: Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\阶段四_数据收敛_迁移_feeb287c.md" lines="1-98">
     1→# 阶段 4（修订）：运行元数据统一 MySQL，正文与产物统一 MinIO
     2→
     3→## 目标与边界
     4→
     5→- 运行元数据（状态、时间、attempt、错误、历史、计数摘要、报告 ArtifactRef）只落 MySQL；报告正文、RTL、日志、波形、导出包字节只落 MinIO。
     6→- 删除 SQLite 运行路径：`V2RunStore`、`SqliteRunSource` 及 `CHIPDESIGN_V2_STATE_DB` 读取分支全部退场；旧库先只读统计、导出归档后下线（或按确认结果做一次性导入）。
     7→- 明确砍掉：持续双写、outbox、projection heads、切新读闸门、cutover/rollback 演练。保留：`RunProjection` 契约、`RunQueryService`、统一鉴权读取、来源适配器（v2 / enterprise）。
     8→- 不新增 EDA 执行模式，不改验证指纹与 Reference Model，不 push/merge/reset，不删除旧表旧列，不联网，不使用真实密钥。
     9→
    10→## 存储与配置（单实例多 schema）
    11→
    12→- 单 MySQL 实例三 schema：`cda_main`（生产）、`cda_test`（测试，每次由迁移脚本重建）、`cda_scratch`（演练）。
    13→- profile 解析：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 `main`）；每 profile 独立 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE`，保留 `CDA_MYSQL_*` 作为 `main` 的兼容回退。三套账号权限不同（main 无 DDL、test 可 DDL、scratch 可 DDL）。
    14→- 破坏性守卫：`apply_schema`/`db-reset`/清空桶前，库名必须包含 `test`（或显式 `--profile scratch` 且库名含 `scratch`）；否则 `ConfigurationError` 拒绝，不提供 `--force`。
    15→- 测试默认只连 `cda_test`：`tests/support/mysql_env.py` 在 profile≠test 或库名不含 `test` 时直接 `InfrastructureFault`。
    16→- MinIO 独立桶：`cda-artifacts-main` / `cda-artifacts-test`；测试清理只允许作用于名字含 `-test` 的桶，代码内做桶名守卫；生产桶不建不删，只读检查存在性。
    17→
    18→## Schema 迁移契约
    19→
    20→- 新增 `platform_schema_migrations(migration, checksum, applied_at)` 记录已应用步骤（`base`、`phase4_platform_runs`），checksum 为对应 DDL 文本 sha256。
    21→- `PlatformDatabase.ensure_schema()` 语义翻转：只读校验 `platform_schema.version` 与迁移标记 checksum，缺表/缺标记/版本不符一律 `ConfigurationError`；不建表、不改列。
    22→- 新增 `PlatformDatabase.apply_schema()`：仅迁移 CLI 调用，执行 `CREATE TABLE IF NOT EXISTS` 并写入迁移标记；重复执行幂等，checksum 变化拒绝。
    23→- 现有 20 余处 `ensure_schema()` 调用点不改名，随语义翻转自动变成启动校验（`_schema_ready` 缓存保留）。`MySQLArtifactIndex.ensure_schema()` 同样改为校验，`artifacts` 表改由迁移命令建立。
    24→- 启动顺序契约写入部署文档：先 `migrate schema-apply`，再起服务；顺序颠倒则启动失败（期望行为）。
    25→
    26→## 运行状态存储（`platform_runs`，新增表）
    27→
    28→- 列：`run_id`(PK)、`design`、`status`、`request_json`、`submitted_at`、`started_at`、`finished_at`、`attempt`、`report_ref_json`、`errors_json`、`history_json`、`isolation_json`、`counts_text`、`created_at`、`updated_at`。
    29→- 报告正文不落 MySQL：`report_ref_json` 指向 MinIO Artifact；列表/摘要读 `counts_text` 与状态列，详情/导出/Canvas 才按需求从 ArtifactStore 取正文并校验 checksum。
    30→- `app/persistence/run_store.py` 提供 `MySqlRunStore`（create / mark_running / finish / get / records / count_active / stats / mark_interrupted），事务边界沿用 `PlatformDatabase.transaction()`，状态迁移条件写（`WHERE status='PENDING'` 等）保证不二次收口。
    31→- `RunRecord` 与状态常量迁到 `app/models/run_record.py`；`report` 字段改为惰性读取（`report=None` + `report_ref`），由查询层按需加载。
    32→- 启动恢复保留：把遗留 `PENDING/RUNNING` 条件更新为 `INTERRUPTED` 并追加说明，不推断成功、不重跑。
    33→
    34→## 查询与授权
    35→
    36→- `app/runtime/run_query.py`：删除 `SqliteRunSource` 与只读 SQLite 打开逻辑；新增 `MySqlRunSource`（读 `platform_runs` + 报告 Artifact，`revision` 固定 1、`revalidated=False`、`delivery_complete` 仅当报告可完整解析时成立）；`EnterpriseRunSource` 保留（job/execution/simulation 证据）。
    37→- `RunProjection` 模型不改字段语义，仅去掉 revision 递增含义；不新增投影表。
    38→- 统一授权读取保持在查询服务内：scope 只来自 `platform_legacy_runs` 映射或企业来源行，不从 run_id 前缀解析；未映射/跨 workspace 返回 404。
    39→
    40→## 旧 SQLite 处置（统计已完成）
    41→
    42→- 现状：`runs/v2/api.sqlite3` 共 6 条（PASSED 3 / BLOCKED 2 / FAILED 1），4 条有报告；提交区间 2026-11-20T16:33Z–2026-11-23T03:19Z，最近结束 2026-11-23T03:20Z；`platform_legacy_runs` 0 行，即可映射 0、未映射 6。
    43→- 默认处置：`app/persistence/run_archive.py` 只读导出 JSONL + manifest（含每行 sha256、行数、库 checksum）到受控证据目录；导出校验通过后把 SQLite 标记为只读归档并停止读取，不删文件、不导入。若改为保留可查询性，则走一次性 `run_import.py`（先补映射、再导入、再逐条对账），不保留持续双写。
    44→
    45→## 测试与故障语义
    46→
    47→- `tests/support/mysql_env.py`：解析 test profile、库名守卫、连接探测；不可用即 `InfrastructureFault`（退出码 69），禁止 `pytest.skip`。
    48→- `tests/support/memory_run_store.py`：纯逻辑单测用内存实现（实现同一 `RunStore` 协议），不连 MySQL。
    49→- 集成测试 `tests/integration/t
```

## [Q43] jsonl-line 86  (命中: Canvas)
```text
<system-reminder>
The current system time is Tuesday, November 24, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
批准按清单继续实现，旧 SQLite 按"只读归档后下线、不导入"处理。补充约束：
1. 现阶段只实现，不运行任何测试/验证；不 pkill、不 prune、不删除文件/桶/卷、不新增一次性脚本。
2. 提供统一入口（如 make db-init：schema-apply + 桶创建，仅作用于指定 profile），并在 docs/runbook.md 写明"未迁移即启动会失败"的处理步骤。
3. run_archive：导出 JSONL + manifest（行数、每行 sha256、库 checksum），原 sqlite 文件不删除不改写；归档校验通过后才停止读取。
4. 桶清理与 db-reset 在代码层校验名称含 test/scratch，不满足一律拒绝；main 不提供 force。
5. MySQL/MinIO 数据卷配置放 WSL ext4 路径（由配置推导，不写死个人路径），compose 中设置资源与容量上限；初始化 SQL 只用占位密码，真实凭据仅环境变量。
6. MinIO 不可用时，列表/摘要仅读 MySQL 状态列与 counts_text 仍可用；详情/导出/Canvas 返回 503。
7. 不改受保护文件、样本、隐藏测试、E1.7 契约。
完成后只汇报新增/修改/删除文件清单与"统一测试时需验证项"，然后停止。
</user_query>
```

## [Q46] jsonl-line 90  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q50] jsonl-line 99  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q53] jsonl-line 105  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="aa97a71d-700c-4fb4-a0c7-163170ce47ab" title="RTL Harness 全仓可重定位性审计与命名路径收口">
## Task description
- Core requirement: 对 chipdesign-agent（RTL Agent Harness）执行 E1.5 全仓 Relocatability Audit，排查未暴露的绝对路径、artifact 命名、spec↔RTL 接口契约适配问题；只允许只读扫描 + 新增测试 + 非保护性修复（先出 diff），禁止 live LLM 调用、改 prompt/阈值/隐藏测试/样本、动 Docker。
- Task background: E1 基线已发现 INTERFACE_CHANGED 95 次、artifact 名超 128、暂存 Makefile bind-mount 路径漂移等缺陷；需判断是否还有同类未踩到的问题，并为 247×3 全量实验前给出风险分级。

## Execution process
1. 绝对路径扫描（out/e15/a02_abspath.py）：初版用 rglob 遍历过大目录被取消，改为 os.walk 剪枝并把扫描面拆成"源码面 651 文件 / 证据生成物 24 文件"两层，命中按 A/B/C/D 分类，结果 228 条源码面命中（A=117、C=92、D=19）。
2. 逐条人工复核 D 类：docker/Dockerfile 与 bench/mutants/docker_sample.py 的 /opt/eda 属容器内固定布局归为 A；tests/integration/test_docker_isolation.py 与 docker_checks/*.sh 写死宿主 /home/aw、/mnt/c/Users/aw 判定 HIGH，但两文件在受保护清单内只能报告。
3. Artifact 命名入口清点：共 16 个生成点（app/graph/nodes.py 7 处 f"{spec.design}_*"、cocotb_runner 3 处 artifact_name、debug_policy 2 处、coverage.py 2 处、workers.py 1 处写死 fifo、run_workflow 1 处 design_label）。
4. 契约三向核对（a04_contract.py / a04b_contract_samples.py）：复用生产代码 load_spec_yaml + extract_interface + contract_from_spec，26 个 examples/<design> 全部 CONTRACT-OK；250 份样本 RTL 中 248 OK，差异 2 处——负例 fifo_iface.sv（预期）与 cirfix_mux_4_1_kgoliya_buggy1（真缺陷）。
5. 缺陷定性：mux 样本 truth.json 标 defect_class="port_width"，唯一合法修复须把 output reg out 改成 [3:0]，必被 check_interface_unchanged 判 INTERFACE_CHANGED → 结构性不可修；量化边界 cirfix 1/20、mutants 0/201。
6. 修复 F1：examples/common.mk 新增 REPO_ROOT ?= $(abspath $(ROOT)/../..) 并把 PYTHONPATH、verify 的 check_results.py、coverage-verify 三处层级推导改用 $(REPO_ROOT)，使暂存工程（staged Makefile 已显式定义 REPO_ROOT，?= 不覆盖）也能正确解析仓库根。
7. 修复 F2：cocotb_runner.artifact_name 新增 _sanitize_name 净化非法字符；首轮测试暴露"全非法字符退化成同一个 x 丢唯一性"，补 hash 后缀修正。
8. 修复 F3/F4：design_label 从 scripts/run_workflow.py 下沉到 app/agent/spec_source.py 作单一来源，并把 except (OSError, ValueError) 扩到 ChipDesignError（原写法捕不到 load_spec_yaml 实际抛出的 SpecValidationError，回退分支是死代码）；app/api/workers.py 的 design="fifo" 改为 design_label(example_path, spec_path)。
9. 新增 tests/unit/test_relocatability.py 共 16 条测试：真跑 make 验证两层仓库根解析、7 组非法字符净化、超长+全非法唯一性、坏 spec 回退、worker 命名随 spec、mux 补丁真实被接口闸门拒绝；make 探测需 PATH 未命中时回退 ~/.local/eda/bin/make。
10. 全量 pytest：4 failed, 662 passed, 7 skipped, 3 deselected in 446s，较 E1 基线 +16 passed 且失败集合不变（4 failed 全为 Docker 镜像缺失的环境失败）。
11. 受保护文件审计（a06_protected_diff.py）：47 项中 45 未变，debug_policy.py 与 patches.py 与 p8 快照不一致，经 out/e1/e_evidence_seg3/5.md 与 PROGRESS.md 追溯确认是 E1 的 C-12 改动遗留、非本轮引入。
12. 报告落 out/e15/E15_REPORT.md 并按十项口径汇报，给出 BLOCKER/HIGH/MEDIUM/LOW 分级，停止等待授权。

## Related files
- /out/e15/a02_abspath.py
- /out/e15/a04_contract.py
- /out/e15/a04b_contract_samples.py
- /out/e15/a06_protected_diff.py
- /out/e15/E15_REPORT.md
- /examples/common.mk
- /app/tools/eda/cocotb_runner.py
- /app/agent/spec_source.py
- /app/api/workers.py
- /tests/unit/test_relocatability.py

## Notes
- Windows 侧 python 是 Microsoft Store 占位符不可用，所有脚本必须经 wsl -d Ubuntu + ~/.venvs/cda/bin/python 执行；PowerShell 会把多行引号命令吞进续行缓冲导致会话卡住，需先发一个闭合引号恢复，之后一律走 .py + py.sh 包装器，禁止内联多行 python。
- 审计脚本第一版把生成物（examples/*/out/coverage/**、sim_build、bench/mutants/report.json）与源码混在一起统计，命中数失真；分两层后结论才可解释。
- SearchReplace 写入中文注释出现过乱码字符（"l省"），编辑后需复查非 ASCII 内容。
- 仓库无 git commit，git diff 为空，修改文件清单与受保护审计只能靠自写 sha256 比对脚本与 mtime 佐证。
- 发现另有并发会话在同一时刻写 out/e1/e_evidence_seg{4,5}.md 与 PROGRESS.md，为避免覆盖选择不改 PROGRESS.md。
- 尚未解决：API 非 fifo 设计因 deps.testbench_relpath/golden_rtl_relpath 固定 fifo 路径必然在 verify.prepare 
```

## [Q54] jsonl-line 106  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q67] jsonl-line 143  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q78] jsonl-line 165  (命中: Canvas)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\scratch\p4a-startup-failclosed.sh
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Tuesday, November 24, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
现在docker里部署的cda eda mysql minio乱七八糟，我只想要一个用于开发里测试验证的，你看看是不是删除一些合适。还有仓库基线怎么就乱了，基于ruff 不通过：改动集 209 个 Python 文件共 913 条（HEAD 898，本分支新增 15 条），全是 E501/I001/F401/F541 风格项，无功能问题；仓库基线本就不干净，未在验收窗口内顺带改被测代码。
main 的 MinIO 桶未创建：探测返回 MinIO 桶不存在 (bucket='cda-artifacts-main')，所以主 profile 的详情/导出/Canvas 在当前环境会 503。建桶属部署动作（db-init PROFILE=main --allow-production），本轮未执行，避免未经授权创建生产资源。
运行中的 cda-app:1.0 镜像是修复前构建，未重建，因此线上容器未做复验（本轮用源码 + 真实 MySQL/MinIO 的进程内只读复验替代）。
未提交任何代码；runs/archive/20261124T-p4a 是新增归档目录，源库保持只读、不删除、不导入。这些问题，你规划一下怎么整合到一个标准
</user_query>
```

## [Q80] jsonl-line 169  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image i
```

## [Q87] jsonl-line 197  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="v2 产物 uri 为逻辑标识且前端只经端点取字节">
chipdesign-agent 的 ArtifactRef.uri 是逻辑标识 artifact://…，不是可直接访问的 URL。前端 web/src/api/client.ts 统一通过 /v2/runs/{id}/artifacts/{name}?version=N 获取预览和下载字节，不直连本地路径或 MinIO。服务端读取时校验 checksum，并返回 X-Artifact-Checksum / X-Artifact-Version。当前 ArtifactStore 已支持本地存储及 MinIO 字节、MySQL 元信息的远程分层，但**运行元数据（状态、摘要、报告引用）已统一落 MySQL platform_runs 表**；ArtifactRef 逻辑 uri 约定不变。存储后端切换不要求页面改用对象存储地址；今后大文件传输优化应保留服务端鉴权和稳定的版本寻址。同一逻辑产物名可能对应 visible、hidden 或其他阶段的不同版本，取证与分享须显式绑定版本，不能把 latest 当成可复现引用。
</memory>
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描">
本条是《Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定》的实现机制补充（约定本身以该条为准，此处不复述分层结论与 fail-closed 策略）：

1. **rebuild_index 机制**：MySQL 表可随时丢弃并从 MinIO 重建。每个版本目录下存有 `meta.json`（`<run_id>/<name>/vNNNN/meta.json`），配合 `MinioArtifactBackend.list_prefix()` + `ArtifactStore.rebuild_index(run_id)` 完成无损恢复；Protocol 中 `list_prefix` 为可选能力，未实现时 rebuild 返回明确 ConfigurationError。

2. **写入路径 put_bytes()**：版本分配(`_allocate_version` 起点取 max(本地最大序号, 索引最大序号)，由 `Path.mkdir()` 原子竞争做跨进程仲裁)→ `_guard_indexed_version` 预检 → 本地内容+meta.json → MinIO 内容+meta.json → `MySQLArtifactIndex.record()` 幂等登记（仅 ER_DUP_ENTRY=1062 回查 checksum，一致视为重放、不一致抛 ArtifactIntegrityError）。写锁粒度为 per-(run_id, name) 分桶。

3. **读取反直觉点**：`versions()` / `manifest()` 直接返回 MySQL 结果、**不回退本地文件系统扫描**。若历史运行未迁移至 MySQL，即使 MinIO 有数据，API 仍返回空列表（前端显示"运行成功但零产物"），必须靠 rebuild 入口恢复——而该入口目前无公开 API/CLI/Make 目标。

4. **范围边界**：用户明确否决了 project_files/snapshots/verification_tasks 跨 run 输入复用表（docs/mysql-schema-draft.md 顶部标注"已否决"），中间产物不建独立检索维度，只靠 run_id 前缀列举。
</memory>
<memory id="3a38fac5-068f-4e2e-bf40-090f4225e466" title="RunWorkspace 唯一落盘根与 SBY 原生状态只读">
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`；任何新 EDA 工具接入都不得再往 `examples/<design>/sim_build` 或 `examples/<design>/out/coverage-*` 直接写，否则重新引入 replay 与 verify 并发互相污染的缺陷。构建缓存键由 trace / coverage / 隔离模式 / 工具版本四要素组成并落成 `build-key.json`（位于该 build 目录内），覆盖率报告解析从该键回查工具版本而不是重新探测环境。
   - 与沙箱挂载布局的关系：沙箱侧文档中的 `<example>/sim_build`、`<example>/out` 两个可写子挂载是 **H1 之前的历史布局**（Phase 6.5 逃逸测试当时的证据口径）；H1 之后宿主侧产物一律落 scratch/<run_id>，`isolation.py` 的 `sandbox_mount_plan` 随 workspace 走。**可写子挂载的实际取值以调用方传入的 `with_mounts(...)` 入参为准，不是固定层级**：仿真侧传工作区内的 build 目录，而 `app/tools/eda/coverage.py` 传的是整个 run_dir（`CoverageRun.isolation["mounts"]["writable"] == [str(run_dir)]`，仓库根以 read_only=True 挂载）。写测试断言时必须回读调用点，不要照抄旧路径也不要臆测成 build 子目录。改挂载布局时同样以 `sandbox_mount_plan` 的实际入参为准。
2. 形式化结论的唯一来源是 SBY 自己生成的状态与引擎日志：`app/tools/eda/sby.py` 的 status 只做只读解析，文件缺失一律拒绝而不推断、不补造。`app/tools/eda/formal_environment.py` 只提供候选工具组合的显式登记，不代表组合已锁定。SVA 一律用 bind 文件挂接（`examples/<design>/formal/*_sva.sv`），禁止改写被测 RTL 主体。
3. 失败上下文采集点固定在"执行之后、解析 results.xml 之前"（`failure_context.json` 落在 `results_path.parent`），窗口为最近 32 次采样；缺窗口不补造。公开调试上下文 `app/agent/context/debug_context.py` 只能承载中性引用（checksum、版本别名、结构化 ref），bug 名与隐藏测试内容必须在构造阶段就被排除，事后过滤不可靠。

工具类逻辑统一放 `scratch/tools/`，禁止写入 out/ 等证据目录；清理入口 `make clean-scratch` 默认 dry-run + 白名单。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变
```

## [Q88] jsonl-line 198  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="c54b6d9b-10bc-47e8-8ab8-a3d5f2abec3a" title="health接口runs计数key为小写与状态枚举大小写不一致">
chipdesign-agent 项目中，`/v2/health` 接口返回的 runs 计数字段使用**小写 key**（如 `running`、`pending`、`passed`、`failed`），而运行状态枚举 `RunStatus` 使用**大写值**（`RUNNING`、`PENDING` 等）。前端读取 health.runs 时必须用小写 key，否则徽章永远显示为 0。正确写法：`health?.runs["running"] ?? 0`。（来源：SidebarNav.tsx 修复 + app/api/v2/service.py 中 stats.get("RUNNING") 映射到 "running"）
</memory>
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 make v2-serve PYTHON=~/.venvs/cda/bin/python`（WSL 下从 /mnt/c/... 仓库根执行；make 位于 ~/.local/eda/bin/make）。关键点：① 隔离模式由进程启动时的环境变量固定，无法从外部注入，改配置只能重启进程；API 提交恒按不可信输入处理，未设 `EDA_ISOLATION=docker` 时 health 显示 `isolation.effective=none`，此时 `POST /v2/runs` fail-closed 返回 503，而 Dashboard/Runs 只读页面仍正常。② Docker 镜像必须用 `cda-eda:6.9`，`cda-eda:6.8` 缺 pydantic 会在 docker 仿真时报 ModuleNotFoundError。③ CORS 生效验证：带 Origin 发 OPTIONS 预检应返回 200 且含 access-control-allow-origin/methods，实际 GET 响应还应 expose X-Artifact-Checksum/X-Artifact-Version/X-Export-Package。④ 请求体 `options.trace_format` 默认 `none`（不产波形），须显式传 `"trace_format":"vcd"` 才生成 dump.vcd；传 `fst` 触发 UnsupportedToolError 使该次运行失败。⑤【阶段四修正】运行状态库已从 SQLite(runs/v2/api.sqlite3) 迁移到 MySQL platform_runs，CHIPDESIGN_V2_STATE_DB 不再被读取，重启不再对旧 SQLite 做 INTERRUPTED 标记；MySQL 侧的遗留活动记录恢复语义以新代码为准，引用本条时勿再假定存在 SQLite 状态副作用。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 工作流指纹漂移边界与 StageStatus 枚举约束_1">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INS
```

## [Q90] jsonl-line 204  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="696ed130-003f-4aed-bd9e-133e33fdd11c" title="H1 运行目录隔离与构建缓存键改造落地">
## Task description
- Core requirement: 按用户硬约束（只实现功能、不运行任何测试/验证/清理）完成 H1：scratch/<run_id> 运行目录隔离（含并发安全 run_id）、构建缓存键纳入 trace/coverage/隔离模式/工具版本、去除写死的 /mnt/c 与 /home/aw、批量任务前磁盘余量检查、make clean-scratch（白名单 + dry-run）、保留策略文档。
- Task background: 此前 replay 与 make verify 并发在同一 examples/<design>/sim_build 与 out/coverage-* 上互相污染，且宿主侧临时脚本堆进证据目录；E1.7 契约与受保护文件（样本、隐藏测试、mutants）已冻结不可改。

## Execution process
1. 新增 app/runtime/workspace.py：RunWorkspace.create 生成带并发安全 run_id 的独立 scratch 工作区，暴露 workspace.path / build_dir / active，作为所有仿真产物的唯一落盘根。
2. 新增 app/tools/eda/build.py + simulation.mk：构建缓存键由 trace、coverage、隔离模式、工具版本组合而成（产出 build-key.json），使不同模式的产物不再共用同一 sim_build。
3. 改 app/tools/eda/cocotb_runner.py：删除写死路径，改为 RunWorkspace.create → executor.for_workspace(workspace.path) → SIM_BUILD=<workspace>/build，并把 execution.json / failure_context.json 落在 results_path.parent；同时用 self._location 映射替代原 "rtl/fifo.sv" 常量。
4. 改 app/tools/eda/coverage.py：以 coverage-<uuid4hex> 运行目录 + build-key.json 记录构建键，报告解析从该键回查工具版本而非重新探测环境。
5. 改 app/runtime/{process.py,isolation.py,whitelist.py}：ProcessExecutor 增加 for_workspace；isolation 挂载布局随 workspace 走；whitelist 登记 sby/yosys 相关命令位点并放开新环境变量。
6. 去写死路径：扫描确认 app/ 下已无 /mnt/c 与 /home/aw；scripts/{bootstrap_eda.sh,probe_env_wsl.sh,setup_wsl_env.sh}、tests/integration/test_docker_isolation.py、docker_checks/*.sh、tests/fixtures/** 中的命中全部归入"受保护/仅列清单"范围而未修改，仅在 docs/scratch-retention.md 里成文。
7. 新增 scratch/tools/clean_scratch.py：默认 dry-run + 白名单目录校验，绝不触碰证据目录。
8. 改 Makefile（新增 clean-scratch 目标）、.gitignore（忽略 scratch 产物）、docker/Dockerfile（保留 root 拥有的 /home/aw 说明段但不再被宿主路径依赖）、bench/e1/runner.py 与 scripts/{bench_debug.py,verify.py,run_fifo_sim.py}：批量任务前调用磁盘余量检查、入口串行委托 scratch 运行器。
9. 新增 docs/scratch-retention.md 记录保留策略与未迁移边界（冻结代码的补丁输出、旧的直接 make 入口仍不走新运行器）。

## Related files
- /app/runtime/workspace.py
- /app/tools/eda/build.py
- /app/tools/eda/simulation.mk
- /app/tools/eda/cocotb_runner.py
- /app/tools/eda/coverage.py
- /scratch/tools/clean_scratch.py
- /docs/scratch-retention.md
- /Makefile
- /app/runtime/isolation.py
- /scripts/run_fifo_sim.py

## Notes
- 用户在上一轮因"边清理边新增临时脚本"强烈不满，故本轮所有工具类逻辑一律放 scratch/tools/，禁止写入 out/ 等证据目录，且全程零执行（不跑 pytest/make/replay/pkill/prune）。
- 旧结论"app/ 内不存在写死绝对路径"经 grep 复核成立，真正的残留集中在 scripts/*.sh、tests 与 docker 侧，这些属受保护面只能列清单不能改，避免把"已收口"误报为"已全部消除"。
- 未做运行时验证，因此缓存键命中率、clean-scratch 白名单是否漏项均属待验证状态，不得当作已完成结论引用。

## Task overview
partially completed（实现完毕、等待统一测试授权）：新增 4 个模块 + 1 份文档，改造 runner/coverage/runtime/Makefile/Dockerfile/bench 与 3 个脚本；建立了 scratch 隔离运行目录、四要素构建缓存键、磁盘余量准入与 dry-run 清理入口；写死路径在应用层已清零、受保护侧仅登记清单。遗留：冻结补丁输出与旧 make 直连入口尚未迁移到新运行器，全部功能未经任何执行验证。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 
```

## [Q97] jsonl-line 226  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）
```

## [Q98] jsonl-line 227  (命中: 不动, Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- 核心需求：按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- 任务背景：原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Task overview
部分完成：工作台改造与 P0 收口已完成，typecheck exit 0、vitest 9 files / 69 tests 全通过、build 成功（CSS 14.50 kB、JS 270.71 kB）；浏览器实测 7 项通过且抓到 4 个真实缺陷并修复。仍未做且有明确理由：回归基线界面（后端 /v2/regression/* 已有但前端零引用）、SSO/项目权限/服务端筛选（需改后端契约）、窄屏与 Copy id 无证据、未 git commit。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后
```

## [Q100] jsonl-line 230  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q101] jsonl-line 232  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端React+Vite+TS技术栈与依赖演进">
项目前端（web/）采用 React 18 + Vite + TypeScript，无组件库（不使用 MUI/AntD 等），样式为手写 CSS（styles.css）。运行依赖：react、react-dom、react-router-dom、monaco-editor / @monaco-editor/react（代码与 Diff 视图）、@xterm/xterm（日志终端）。新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。

重要更正：@xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走**自研 Canvas 2D**方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。注意：依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警。
</memory>
<memory id="8ea7e96c-ffa0-4af3-8245-c92f2e2e5a24" title="v2 阶段级续跑与跨 run 产物检索六项收口">
## Task description
- Core requirement: 在 chipdesign-agent 上把"查 MySQL 展示中间产物 + 前端打开查看 + 就地重跑这一块并修改"这条需求做完整，随后按用户列出的六点依次实现：① 续跑 run 在界面上看不出只跑了一部分；② 不能改 Specification/需求文本；③ 不能只重跑单个 EDA 阶段；④ RTL 编辑只支持单文件 ≤64 KiB；⑤ 没有跨 run 产物检索；⑥ 失败 run 缺少到 RTL 的修复联动。
- Task background: v2 已有 /v2/runs/{id}/artifacts（minio+mysql 模式下 manifest() 直查 MySQL 索引）与 ArtifactTable 预览；上一轮交付了 POST /v2/runs/{id}/rerun 与 prepare_resume 装配期校验，但报告 partial/resumed_from 只在导出包里，界面零渲染；eda 入口会重跑全部已启用 EDA 阶段且仿真前置门禁读的是本轮空记录。

## Execution process
1. app/workflow/v2/schemas.py：ResumeRequestV2 / ResumedFromV2 增加 eda_stages（仅 eda 入口、非空、去重、必须是 options 已启用集合的子集），resumed_required_stages(options, stage, eda_stages) 支持收窄，delivery_gate 按收窄后的集合判 PASSED。
2. app/workflow/v2/services.py：prepare_resume 计算并校验 selected_eda，ResumePlanV2 携带 eda_stages 并写入 resumed_from 溯源。
3. app/workflow/v2/graph.py：initial_state_v2 在续跑时注入 base 的 specification/rtl/dependency_manifest，并把 eda_stages 收窄写入初始 State；START 边按 services.resume_plan.stage 直接落到入口节点。
4. app/workflow/v2/nodes.py：修掉既有缺陷——design 节点此前完全不消费 request.rtl，registered/inline 且无 LLM 时必抛 DesignGenerationError；改为 pending_candidate > state.rtl(续跑注入) > request.rtl.artifact > LLM 生成四级优先，source 分别标 debug_candidate / resume_rtl / request_rtl。
5. app/workflow/v2/nodes.py：新增 _eda_resume_simulation，eda 入口且本轮无 history 时改读 base 报告 final_stages() 的 visible/hidden 证据（重新校验 status/checksum/通过计数），不再假装本轮仿真通过；_decide_status 传 eda_stages。
6. app/models/coverage.py：修掉 round-trip 缺陷——CoverageMetric.percent 与 CoverageFile.uncovered_* 是 computed_field，落盘 JSON 再 model_validate_json 会被 extra="forbid" 拒绝，任何带覆盖率的 run 走到 finalize 即 ValidationError；加 before-validator 丢弃派生键后由字段自动重算（保持 forbid 语义，不放宽成 ignore）。
7. app/api/v2/{schemas,service,runner}.py：V2RerunRequest/V2ResumeInput 增 eda_stages；service.rerun 把载荷构造处的 pydantic ValidationError 包成 InvalidRequestError（此前 registered RTL 会让端点抛 500）；runner._resume_request 从 base report 读 requirement/spec/options 并继承 llm_mode。
8. app/api/v2/{schemas,service,app}.py：新增 GET /v2/artifacts?q=&kind=&limit=&runs=，用 records(limit=runs+1) 判断窗口外是否还有 run，返回 items/total/scanned_runs/scanned_limit/truncated；不建全局索引，逐 run 调 manifest()。
9. 前端：RunDetailPage 按 report.resumed_from 渲染 partial 徽标并在页头事实行与 Verdict 段各给一条 base run 链接；RerunPanel 只读展示继承的需求 + 克隆改需求链接、收集 RTL Artifact 名多于一个即禁用内联编辑并列出文件名、eda 入口给出固定顺序的阶段勾选（全不勾禁用提交）；新增 pages/ArtifactsPage.tsx(/artifacts)、components/FailureFixLinks.tsx、client.searchArtifacts/rerunRun、types 的 ResumeStage/RerunRequest/ResumedFrom/EdaStageName。
10. 测试补齐并实跑：tests/unit/test_v2_resume.py 新建 18 例纯契约；test_workflow_v2_workflow.py 追加 5 例续跑闭环（含 eda 只重跑 coverage 一例，需 FakeEdaStages 与 _services(run_id=/eda= 参数）；test_api_v2.py 追加 5 例 rerun HTTP（404/202 继承/inline+options/422/
```

## [Q102] jsonl-line 233  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="84adfbf5-efa2-4ceb-a53b-a4d31e902bc2" title="sandbox_mount_plan 必须被 workers 与 health 双侧消费">
chipdesign-agent 的沙箱（isolation: docker）实现存在一条跨层不变量，只在真实容器跑通后才成立：

1. 挂载布局的唯一来源是 `app/runtime/isolation.py` 的 `sandbox_mount_plan(plan, repo_root, example_dir)` + `plan.with_mounts(...)`；它必须被**两处同时**消费——`app/api/workers.py`（实际执行）与 `app/api/app.py` 的 `/health`。只接一处会导致健康检查显示的 mounts 布局 ≠ 运行时真实布局。
2. 只读源码根带来两个强制连带改动，缺一即失败：(a) 可写子目录必须在 docker run 之前由宿主 `ensure_writable_mounts()` mkdir，否则 Docker 以 root 创建该目录而以宿主 uid 运行的进程写不进；(b) cocotb 的仿真二进制在 make 的 cwd 落盘 `dump.vcd`，只读根下必须走 `app/tools/eda/cocotb_runner.py` 的 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd` 重定向。
3. 测试侧同源约束：`tests/integration/test_docker_isolation.py` 通过 `P65_SANDBOX_READ_ONLY` 环境变量复用同一个 `sandbox_mount_plan`，使"加固前/加固后"两条路径都由生产代码决定，而不是测试自己拼参数。

## Notes
- 具体的 docker run 命令行形态、`argv_wrapper` 白名单校验位置、以及 `<example>/sim_build`、`examples/<design>/out` 这类 H1 之前的历史挂载路径，均以「Docker 沙箱隔离实现清单与 cda-eda 镜像演进链」和「运行产物必须落 scratch 工作区」两条为准；本条只保留跨层接线不变量，改布局时以 `sandbox_mount_plan` 的实际入参为准。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 工作流指纹漂移边界与 StageStatus 枚举约束_1">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 w
```

## [Q103] jsonl-line 234  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点
```

## [Q107] jsonl-line 240  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 测试环境需手动 Mock Canvas 与 ResizeObserver">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q108] jsonl-line 242  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="039cb2cf-7e81-4eab-b365-1b578660545b" title="LF 片段匹配 CRLF 源码导致精确替换恒定失败">
Bug 类别：用字符串片段精确匹配源码时，跨平台换行差异导致匹配恒定失败。
根因：登记片段按 LF 书写，而 Windows 检出/工具读入的源码是 CRLF，`text.count(fragment)` 恒为 0，多行片段的变异、补丁、锚点匹配全部退化为 INVALID/未命中；单行片段恰好不受影响，容易误判为"只是某个用例有问题"。
修复模式：匹配前先探测文本自身换行风格（`"\r\n" in text`），把片段统一成同一风格再做唯一性校验与替换；不要反向修改源码文件或放宽唯一性断言，也不要用 `.replace("\n","")` 之类模糊化处理。
可复用边界：适用于任何"声明式片段 + 目标文本"精确替换（变异算子、diff 应用、代码锚点、模板注入）；不适用于已做换行归一化的读取路径（如 Python `read_text()` 的 universal newlines），这类读取会让测试看不到真实的 CRLF 文本，需用 bytes 视角验证。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q114] jsonl-line 277  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="641d800d-8192-4079-b73d-8a1deb7c32e3" title="LLM 来源为单客户端架构，新增来源靠 env 文件而非 provider 注册表">
chipdesign-agent 的 LLM 侧存在两条只在实际改动时才会暴露的结构事实：

1. 单来源架构与扩展点：`app/agent/llm_factory.py` 的 `build_llm()` 只装配一个客户端，`app/agent/provenance.py` 只定义一组 `LLM_MODE / LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_RECORD_DIR`，没有 provider 注册表；`scripts/run_workflow.py` 也没有 `--base-url` / `--model` 参数（只有 `--llm-mode` / `--record-dir`）。因此新增一个模型来源的正确切点是「多一份 env 文件 + 用 CHIPDESIGN_ENV_FILE 指向」，零代码改动；若要做同进程内按名字选来源，必须同时改 provenance.py（变量组与探测）、llm_factory.py（端点与 provenance.client 标签）、run_workflow.py（新 CLI 参数）三处，缺一即配置与报告不一致。

2. 录制目录是来源的隐式约束而非可选项：`app/agent/recording.py` 的指纹只由 prompt+hint 决定，但录制文件里写了 `model`，`RecordingClient` 复用与 `ReplayClient` 回放两处都校验不匹配即报错。所以换来源不换 `LLM_RECORD_DIR` 一定失败，且失败信息容易被误读为录制损坏。

3. 双解释器布局：cocotb 只装在 `~/.local/eda/bin/python`（micromamba EDA 环境），`~/.venvs/cda/bin/python` 里 `import cocotb` 直接 ModuleNotFoundError；而 pytest / pydantic / 工具层跑在 cda venv。凡涉及仿真与覆盖率解析的任务必须显式区分两个解释器路径，不能假设同一 python 两边可用。

## Notes
- 2026-11-18 补充第 4 条结构事实：输出预算 `LLM_MAX_TOKENS` 不在上面那组 provenance 变量里，它由 `llm_transport.DEFAULT_MAX_TOKENS` 提供默认值、`llm_factory` 解析覆盖；改默认值只需动 llm_transport 一处，但要同步 README/.env.example/docs 与 bench 脚本里可能写死的数值（本轮踩点：`out/e15/d20_run_cirfix_live.sh` 曾写死 16384，改为"优先外部环境变量、否则读代码默认并打印实际值与来源"）。
- 同轮新增：录制元数据增加 `max_tokens` / `finish_reason` 字段（`RECORD_VERSION` 仍为 1、指纹算法未变），旧录制缺字段时 `ReplayClient.m
```

## [Q121] jsonl-line 293  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="093565c5-6c57-466e-a648-7c26669dd2f1" title="chipdesign-agent 真实 LLM 录制回放链路打通与 .env 加载修复">
## Task description
- Core requirement: 用户填好 API 凭据后，验证 chipdesign-agent 的真实模型 record → replay 全链路是否可用。
- Task background: 项目通过环境变量（LLM_MODE / LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_RECORD_DIR）配置 LLM；此前因无凭据与出网受限，BLOCKER-003 处于 OPEN，仅用桩端点验证过机制；README 声称复制 `.env` 即可生效，但代码实际不读 `.env`。

## Execution process
1. 凭据定位：逐层探测仓库 `.env`、`.env.example`、Windows User/Machine 环境变量、WSL env 与 shell rc，均无非空 `LLM_API_KEY`；字节级脚本确认磁盘内容未变，判定为 IDE 缓冲区未落盘，改用终端交互式写入后成功落盘。
2. 出网探测
```

## [Q123] jsonl-line 303  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端React+Vite+TS技术栈与依赖演进">
项目前端（web/）采用 React 18 + Vite + TypeScript，无组件库（不使用 MUI/AntD 等），样式为手写 CSS（styles.css）。运行依赖：react、react-dom、react-router-dom、monaco-editor / @monaco-editor/react（代码与 Diff 视图）、@xterm/xterm（日志终端）。新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。

重要更正：@xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走**自研 Canvas 2D**方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。注意：依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- 核心需求：按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- 任务背景：原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Task overview
部分完成：工作台改造与 P0 收口已完成，typecheck exit 0、vitest 9 files / 69 tests 全通过、build 成功（CSS 14.50 kB、JS 270.71 kB）；浏览器实测 7 项通过且抓到 4 个真实缺陷并修复。仍未做且有明确理由：回归基线界面（后端 /v2/regression/* 已有但前端零引用）、SSO/项目权限/服务端筛选（需改后端契约）、窄屏与 Copy id 无证据、未 git commit。
</memory>

```

## [Q124] jsonl-line 308  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="4ab33d69-a1f7-400c-84f5-06a83425aa26" title="前端npm脚本与Makefile集成">
前端工程通过 npm scripts 管理（dev/build/typecheck/test），并在根目录 Makefile 中集成 web-install/web-dev/web-build/web-typecheck/web-test 目标，这些目标不进入 verify 流程且不依赖 Python venv。
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 测试环境需手动 Mock Canvas 与 ResizeObserver">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q125] jsonl-line 311  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q128] jsonl-line 317  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda 容器镜像实际布局与运行依赖现状">
chipdesign-agent 的 EDA 容器侧运行环境实测事实（2026-11-20）：

- 当前生效镜像为 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…），由 `cda-eda:6.8`（sha256:ec23ab19df63…）容器内 pip 补装后 `docker commit` 派生，**不是** Dockerfile 可复现产物；本机无 ubuntu:24.04 与 eda_tools 基座镜像、Docker Hub 不可达，因此重建路径当前不可用。
- 镜像只存在于宿主侧的 Docker 引擎中：容器内部既没有 docker CLI 也没有 daemon，无法从容器内再套一层容器或查询镜像列表。
- 容器内工具链全部在 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`。镜像内 `/opt` 只存在 `eda` 一个子目录。
- 容器内 Python 需自行具备 pydantic 才能导入 app 侧模块；6.9 已安装与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 时表现为容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，仿真结果为 ERROR/SIMULATION_RESULT_INVALID 而非依赖错误。
- 触发方式：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 <venv python> scripts/run_ladder.py --design <d> --seed 20261112 --repeats 3`；不加 `--trusted` 即走 fail-closed，引擎或镜像不可用时返回 ISOLATION_UNAVAILABLE 而不降级为宿主执行。
- 宿主侧仍为双解释器：pytest/工具层用 `~/.venvs/cda/bin/python`，仿真所需的 cocotb 在 `~/.local/eda`（micromamba）环境；宿主 PATH 有 g++，故同一份 CXX 回退配方两侧通用。
- 镜像配置基线：User=1000:1000、Cmd=["/bin/bash"]、WorkDir=/work；commit 派生新镜像时必须用 `--change` 复位这三项，否则继承临时容器的 root 用户与 pip 命令。
</memory>
<memory id="f2f6e2f6-3723-42c8-b53b-4c84d0b26a00" title="trace_format仅支持vcd与none的取值约束">
chipdesign-agent v2运行的trace_format参数约束：默认值为none，不采集波形；只有显式设为vcd且runner产出dump.vcd时才有waveform产物；设为fs
```

## [Q140] jsonl-line 350  (命中: 不动, Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、
```

## [Q142] jsonl-line 353  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q145] jsonl-line 357  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规范」在本阶段被 IMMUTABLE 的"仅实现等待统一授权"覆盖而未执行。
- 只读模式下 GetPro
```

## [Q146] jsonl-line 362  (命中: Phase 2, Canvas)
```text
<system-reminder>
The current system time is Wednesday, November 25, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# RTL Design Workspace — UI/UX 产品级重构需求

## 一、项目背景与改造目标

当前 RTL 在线设计 Canvas 已经具备基础的图形化设计能力，包括：

- Semantic Tree
- Schematic Canvas
- Register / Logic / Counter / Memory 等 Block
- In Pin / Out Pin
- 连线与 Net Name
- Undo / Redo
- Auto Layout
- Template
- Export JSON
- AI Review
- Local Checks
- Inspector

但是当前 UI 更接近开发阶段的功能原型，存在以下问题：

1. 页面布局不够合理，Canvas 空间利用率低。
2. 左侧 Semantic Tree 更像内部数据结构展示，缺乏工程项目导航的体验。
3. 右侧 AI Review 有较多介绍性文字，缺乏真正面向任务的交互。
4. Block、Button、端口等视觉元素比较单一，用户需要通过阅读文字才能理解功能。
5. 缺少设计、验证、综合等工程工作流的统一组织。
6. 用户操作、AI 分析、结构检查之间缺少清晰的交互关系。

本次任务的目标是：

**将现有 RTL Canvas 从功能原型升级为专业的 RTL Design Workspace，使其具备现代 EDA 软件与 AI IDE 的交互体验。**

重点不是增加大量新功能，而是优化现有功能的布局、视觉表达、交互方式和信息层次。

---

# 二、整体页面布局重构

采用现代 IDE + EDA 工具的布局方式。

整体分为五个区域：

1. 顶部：工程导航和工作流切换。
2. 左侧：Project Explorer。
3. 中央：Schematic Canvas。
4. 右侧：Contextual Inspector / AI Assistant。
5. 底部：Verification / Console / Logs。

## 2.1 顶部工具栏

将目前混合在一起的操作重新分类。

### 第一层：工程工作流导航

提供：

- Design
- RTL
- Verify
- Synthesis
- Reports

当前阶段优先完成 Design 工作区的重构。

其他工作区如果已有对应功能，应保留现有入口，不要为了 UI 改造虚构未实现的功能。

### 第二层：当前工作区工具栏

将操作分为：

**编辑操作**

- Select
- Add Block
- Add Register
- Add Memory
- Add Counter
- Add Logic
- In Pin
- Out Pin

**画布操作**

- Auto Layout
- Zoom In
- Zoom Out
- Fit to Screen
- Undo
- Redo
- Grid Toggle
- Net Names Toggle

**其他操作**

- Template
- Export
- More

要求：

- 常用功能使用图标 + Tooltip。
- 不常用操作收纳到 More 菜单。
- 按钮大小、间距、图标风格统一。
- 鼠标悬停时有清晰的视觉反馈。
- 当前激活的工具应有明显的 Active 状态。
- 删除、清空等危险操作应有确认机制。

Ask AI 不应继续作为一个与普通编辑按钮混杂的入口，而应成为右侧 AI Assistant 的主要交互入口。

---

# 三、左侧 Project Explorer 重构

将目前的 Semantic Tree 升级为 Project Explorer。

当前将 IO、Memory、Register、Counter、Logic 平铺的方式不够直观。

建议采用分层树形结构。

例如：

Project: FIFO

├── Inputs
│   ├── clk
│   ├── rst
│   ├── din
│   ├── wr_en
│   └── rd_en
│
├── Outputs
│   ├── dout
│   ├── full
│   └── empty
│
├── Registers
│   ├── write_ptr
│   ├── read_ptr
│   └── dout_reg
│
├── Memory
│   └── storage_array
│
├── Counters
│   └── count
│
└── Logic
    ├── write_ptr_next
    ├── read_ptr_next
    ├── full_logic
    └── empty_logic

具体要求：

1. 支持展开和折叠。
2. 支持搜索 Block / Signal / Net。
3. 点击 Tree 节点时，Canvas 自动定位到对应对象。
4. 选中节点时，Canvas 中对应 Block 高亮。
5. 支持显示对象类型、名称和必要的状态。
6. 支持双击进入子模块。
7. 支持右键菜单，包括 Rename、Edit、Delete、Locate 等。
8. 不要将所有内部实现细节直接暴露给普通用户。

左侧面板应支持收起和展开，避免占用过多画布空间。

---

# 四、中央 Schematic Canvas 重构

这是整个产品最重要的区域。

必须保证 Canvas 是页面视觉中心，不能被左右侧边栏挤压。

## 4.1 画布空间利用率

目前设计图集中在画布左上方，下方存在大量空白。

需要改进：

1. Auto Layout 后自动计算设计图边界。
2. Fit to Screen 应根据实际设计图尺寸自动缩放。
3. 默认打开时将设计图居中显示。
4. 自动布局时尽量减少连线交叉。
5. 模块之间保持合理的间距。
6. 支持正交连线（Orthogonal Routing）。
7. 支持画布平移、缩放和定位。
8. 增加 Minimap，帮助用户快速定位大型设计。

不要简单地将所有 Block 等比例缩小来适配屏幕，应优先保证文字和端口可读性。

## 4.2 Block 视觉设计升级

目前所有 Block 主要依靠矩形框和文字区分，视觉辨识度不足。

需要为不同类型的 Block 设计统一但具有差异性的视觉样式。

建议：

| Block 类型 | 视觉表达 |
|---|---|
| Input | 输入端口图标 |
| Output | 输出端口图标 |
| Register | 寄存器 / 触发器图标 |
| Memory | SRAM / RAM 存储器图标 |
| Counter | 计数器图标 |
| Logic | 逻辑门或逻辑运算图标 |
| Clock | 时钟信号图标 |
| Reset | 复位信号图标 |
| Mux | 多路选择器图标 |
| FIFO | FIFO 存储结构图标 |

### 视觉资源要求

允许并鼓励为 Block、Button、Toolbar 和功能入口增加符合 EDA 风格的视觉资源。

优先使用：

- SVG 图标
- 轻量 SVG 插画
- CSS 绘制的逻辑门符号
- 适量的专业电路符号
- 与组件类型对应的视觉标识

要求：

1. 不同类型的 Block 应具有可识别的视觉差异。
2. 图标应与实际功能对应，不能仅作为装饰。
3. 图标风格统一，避免混合不同设计语言。
4. 优先使用矢量图，保证缩放后清晰。
5. 不要使用大量写实照片、3D 图片或无意义的 AI 装饰图。
6. 不要让图片挤占端口、信号名称和位宽的显示空间。
7. 视觉资源应能够在深色和浅色主题下正常显示。
8. 可以使用图标库，但需要保证统一的线条粗细、圆角和视觉比例。
9. 可以为重要组件设计专属 SVG，例如 Register、RAM、FIFO、Mux。
10. 不允许为了美观而修改 Block 的真实数据结构和端口语义。

### Block 内部布局

建议采用：

- 顶部：Block 类型图标 + Block Name。
- 中间：必要的参数或简要功能信息。
- 左侧：输入端口。
- 右侧：输出端口。
- 底部：必要的类型标签。

端口需要清晰展示：

- Port Name
- Direction
- Bit Width

选中 Block 后应显示明显的边框高亮。

鼠标悬停时可以显示 Tooltip，介绍 Block 类型、位宽和连接情况。

## 4.3 Net 和连接交互

增加以下功能：

1. 点击 Net 时高亮整条连接路径。
2. 自动高亮 Net 的 Source 和 Sink。
3. 关联的 Block 同步高亮。
4. 显示 Net Name 和 Width。
5. 悬停时展示连接信
```

## [Q147] jsonl-line 364  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端React+Vite+TS技术栈与依赖演进">
项目前端（web/）采用 React 18 + Vite + TypeScript，无组件库（不使用 MUI/AntD 等），样式为手写 CSS（styles.css）。运行依赖：react、react-dom、react-router-dom、monaco-editor / @monaco-editor/react（代码与 Diff 视图）、@xterm/xterm（日志终端）。新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。

重要更正：@xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走**自研 Canvas 2D**方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。注意：依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端代码提交前验证规范">
前端代码修改后必须依次运行 `npm run typecheck`、`npm test` 和 `npm run build` 三项检查，确保类型安全、单元测试通过及构建成功后方可视为完成。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q148] jsonl-line 366  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- 核心需求：按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- 任务背景：原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Task overview
部分完成：工作台改造与 P0 收口已完成，typecheck exit 0、vitest 9 files / 69 tests 全通过、build 成功（CSS 14.50 kB、JS 270.71 kB）；浏览器实测 7 项通过且抓到 4 个真实缺陷并修复。仍未做且有明确理由：回归基线界面（后端 /v2/regression/* 已有但前端零引用）、SSO/项目权限/服务端筛选（需改后端契约）、窄屏与 Copy id 无证据、未 git commit。
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 测试环境需手动 Mock Canvas 与 ResizeObserver">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="37e5ce14-8bc1-4141-9934-029eac2704f2" title="前端不摆无效按钮：能力探测只描述服务端，本机不可探测时直接删路径">
项目遵循“不摆无效按钮”原则，但对本机能力的处理已升级为一刀切结论：

1. 依赖后端进程/环境的按钮（如在宿主机启动 GUI 工具），其可用性只能由**服务端**探测决定；客户端一律经 API 端点判断，不得在前端硬编码功能入口。
2. **浏览器无法枚举用户本机已安装的程序**，也没有查询自定义协议是否有处理器的 API；因此任何“检测本机是否装了某工具”的 UI 都是虚假能力，禁止实现，也禁止用“跳转后失焦/超时”这类启发式冒充检测结果。
3. 若某条远程链路对真实用户没有价值（例如在服务端
```

## [Q151] jsonl-line 371  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="aa251844-4e2c-4ec0-922e-c7ee0a980e81" title="保持Web形态而非桌面壳的决策与外部工具桥接方案">
结论：chipdesign-agent 保持 FastAPI + Web 前端形态，不为"能用 GTKWave"改造成 Electron/Tauri 桌面壳；外部工具能力抽成 ExternalToolBridge 接口（web 实现=下载 artifact + 提示外部打开；将来桌面实现=spawn 本地进程），Web 与桌面共用同一套 React 业务代码。

理由与权衡：
- GTKWave 是 GTK3 桌面程序，任何壳（Chromium 或系统 WebView）都只能 spawn 独立窗口，无法嵌入；XEmbed reparent 在 Wayland/WSLg 下不可靠。因此"换壳才能用 GTKWave"的前提不成立，两种形态的实际差别只有"由谁启动它"，一条 bridge 即可覆盖。
- 四联动（代码行号 / 电路图高亮 / 波形时间点 / 修复前后 diff）缺的是锚点数据而非原生能力：DebugContext 刻意把 RTL 引用脱敏为 alias="rtl.sv"、patches.py 的 Hunk(search, replace) 不含行号、FailureWindow 只有 cycle 序号且 WaveformRef 禁止从周期伪造真实时间。换壳不会让任一项变简单。
- 桌面壳若在本机跑 Verilator/Yosys，等于把执行链降级为 isolation: none，与现有 Docker 隔离 fail-closed 红线冲突，取证链、COMPAT 探测与 make verify 门禁都要重做；而 Windows 本机没有 EDA 工具链，最终仍需调 WSL/容器。
- 纯网页无法识别用户本机是否安装 GTKWave：浏览器没有枚举已安装程序的 API，也查不到自定义协议是否有处理器；"跳转后失焦/超时"只是启发式，不能作为"未安装"证据。因此 web 形态下只能如实说明"浏览器看不到你电脑上装了什么"并提供 Download dump；真正要"点击即判定本机未安装"，只有本机助手（127.0.0.1 health 探测，唯一可靠）或桌面壳两条路，且都要求用户额外安装组件。

被否方案及为何仍属合理：Tauri 桌面壳（包体小、能 spawn 进程读本地文件）、VSCode 扩展（宿主自带 Monaco/终端/diff/file:line 跳转，开发量最小）——两者都是可行的分发或产品形态，只是不应作为当前功能的前置重构。Questa 无许可证只探测并报 LICENSE_UNAVAILABLE；GTKWave 保留为下载后外部打开兜底；FST 虽 simulation.mk 支持 --trace-fst 但 v2 trace_format 契约仅 vcd|none，放开需单独一轮。

适用与失效条件：适用于后端继续服务端执行 + Docker 隔离的当前架构。若未来确定要离线单机交付、或产品定位变为 IDE 插件，则本决策应重新评估；一旦引入本机执行，必须先解决 isolation 标记与取证链问题。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q152] jsonl-line 373  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工
```

## [Q153] jsonl-line 375  (命中: Sandbox)
```text
<system-reminder>
The current system time is Wednesday, November 25, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# ChipDesign Unified Execution Evidence — Read-only Architecture Audit

## Objective

Prepare a complete architecture inventory for designing a Unified Execution Evidence Platform.

This is a READ-ONLY audit.

Do not modify source code, database schemas, migrations, API contracts, Docker configuration, MinIO objects, or existing execution workflows.

Do not implement anything.

The purpose is to understand the existing architecture and identify reusable components before designing the unified Execution Evidence model.

## 1. MySQL Schema Inventory

Inspect all existing database models and migrations.

Report:

- Table names
- Primary keys
- Foreign keys
- Important indexes
- JSON fields
- Status fields
- Timestamp fields

Pay particular attention to:

- Runs
- Designs
- Jobs
- Attempts
- Artifacts
- Users
- Tenants
- Execution records
- Runtime records
- Resource usage

For each table, explain its current responsibility and relationships.

Identify duplicate or overlapping concepts.

## 2. MinIO Object Storage Inventory

Inspect:

- Bucket configuration
- Object key generation
- Upload implementation
- Download implementation
- Metadata storage
- Checksum implementation
- Object deletion
- Retention and cleanup
- Presigned URL generation

Identify the exact relationship between MySQL records and MinIO objects.

Provide actual implementation file paths and function names.

## 3. V2 Execution Flow

Trace the complete execution lifecycle:

POST /v2/runs
→ Run Creation
→ Workflow
→ Stage
→ Executor
→ SandboxPlan
→ ProcessExecutor
→ Docker CLI
→ Logs / Reports / Artifacts
→ MySQL / MinIO

Identify every persistence point.

For each execution stage, distinguish:

- In-memory data
- Local filesystem data
- MySQL records
- MinIO objects

Identify information that is currently lost after execution or container cleanup.

## 4. Enterprise Execution Flow

Trace:

Job Submission
→ Queue
→ Claim
→ Attempt
→ ManagedDockerExecutor
→ HostSandboxController
→ Docker Container
→ Stats / Logs
→ Recovery
→ Persistence

Inspect existing:

- Job lifecycle
- Attempt lifecycle
- Fencing
- Container labels
- Resource approval
- Docker stats
- Docker logs
- Recovery
- Evidence retention

Determine which existing components can be reused directly.

## 5. Artifact Manager Audit

Inspect all Artifact-related components.

Report:

- Artifact metadata schema
- Object storage integration
- Upload and download APIs
- Versioning
- Run association
- Access control
- Checksum verification
- Cleanup
- Existing artifact lifecycle

Determine whether Artifact Manager can serve as the object registration and storage layer for Execution Evidence.

Do not assume Evidence and Artifact are identical.

## 6. API and Frontend Inventory

Inspect:

- API route structure
- Run APIs
- Job APIs
- Artifact APIs
- Runtime APIs
- User authentication
- Tenant authorization
- Frontend API clients
- Overview
- Runs
- Designs
- Artifacts
- Enterprise Console

Identify reusable APIs and missing capabilities.

## 7. Deployment and Infrastructure

Inspect:

- Docker Compose
- Backend deployment
- Worker deployment
- MySQL
- MinIO
- Redis
- Message queues
- Scheduled jobs
- Local scratch directories
- Persistent volumes
- Environment variables

Determine whether multiple backend instances and concurrent workers are supported.

## 8. Required Output

Create:

docs/execution-evidence-audit.md

The report must contain:

### A. Existing Architecture Diagram

Show V2 and Enterprise execution flows separately.

### B. Database Relationship Diagram

Show existing Run, Job, Attempt, Artifact and User relationships.

### C. Storage Architecture Diagram

Show how files move from execution directories into MinIO and how MySQL indexes them.

### D. Existing Compone
```

## [Q154] jsonl-line 377  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="443d3d26-7f27-499a-aa6b-afd8780f1925" title="Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定">
用户要求 Artifact 元信息落 MySQL，文件字节（含 VCD 波形）落 MinIO，不把大文件作为数据库 BLOB。当前源码已实现 app/persistence/artifact_index.py 的 MySQLArtifactIndex、app/storage/minio_backend.py 的 MinioArtifactBackend，以及 app/storage/factory.py 的配置装配；CDA_STORAGE_BACKEND 支持 local 与 minio+mysql。远程模式中 MinIO 保存权威字节，MySQL 保存版本、checksum、类型、大小和对象键，本地目录作为工作缓存。远程配置缺失或不可连接时 fail-closed，不静默退回本地。此接线仅表示 Artifact 分层已实现；app/api/v2/store.py 的运行状态仍使用 SQLite，不代表用户、项目或运行记录已迁移到 MySQL。本次核对为源码阅读，不代表当时服务在线状态。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory
```

## [Q157] jsonl-line 381  (命中: Canvas)
```text
<attached_files>
#file:c:\Users\aw\AppData\Local\Temp\aicoding-text-field\feeb287c-dcf0-4bcc-abe9-774f41d5a85b\text-field-content-e86ea257-b8aa-4aff-9bfe-4141e5bd9e10-0455b4f5-8578-4248-82af-47aa5b888b9b.txt
</attached_files>


<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\docs\execution-evidence-audit.md
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Wednesday, November 25, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
'pasted-text.txt'  # 新增一级架构要求：Design Management & RTL-to-Run Lifecycle

## 1. 核心目标

建立完整的 Design-to-Verification 生命周期，使用户能够在 Canvas 中创建和编辑 RTL 设计，将设计保存为不可变 Revision，通过 Revision 创建 Run，自动完成 EDA 验证，并将最终结果和全部执行证据持久化。

产品必须形成完整闭环：

Overview → Project → RTL Canvas → Design Revision → New Run → Job / Attempt / Execution → Artifact / Manifest → Results → Overview。

Canvas 是设计编辑入口，Design Revision 是不可变设计快照，Run 是基于特定 Revision 创建的验证工作流。

不得让 Run 直接依赖可变 Canvas 内容。

## 2. Design Domain

审计现有设计、项目、RTL 文件和 Canvas 数据模型。

在现有 Schema 基础上评估以下实体：

- DesignProject
- Design
- DesignRevision
- DesignFile
- DesignSnapshot
- DesignConstraint
- DesignConfiguration
- RunDesignBinding

不得未经审计直接新增重复实体。

## 3. Canvas 持久化

Canvas 必须支持：

- 创建设计
- 编辑 RTL
- 模块和端口管理
- 模块连接关系
- 文件管理
- 自动保存
- 手动保存
- Draft 状态
- Revision 提交
- 历史 Revision 查询
- Revision 比较
- 历史版本恢复（通过创建新 Revision，不修改历史版本）

必须明确 Canvas 实时编辑状态、已保存 Draft 和不可变 Revision 的区别。

## 4. 不可变 Design Revision

每次正式提交设计版本时生成不可变 Revision。

Revision 必须固定：

- RTL 源文件
- 文件树
- Module Hierarchy
- Top Module
- Constraints
- Simulation Configuration
- Synthesis Configuration
- Formal Configuration
- 其他影响 EDA 结果的输入
- Toolchain Profile 或预期工具链配置
- 文件 SHA-256
- Snapshot Hash
- Revision 创建者和时间

历史 Revision 不得被原地修改。

修改历史设计必须创建新的 Revision。

## 5. Run 与 Design Revision 绑定

创建 Run 时必须明确指定 Design Revision。

Run 必须保存不可变的 RunDesignBinding，至少记录：

- Design ID
- Design Revision ID
- Snapshot ID
- Snapshot Hash
- Input Artifact References
- Toolchain Profile
- Configuration Hash

执行期间只能读取固定 Snapshot。

禁止执行过程重新读取 Canvas 当前 Draft 或最新 Revision。

一个 Revision 可以创建多个 Run。

同一个 Revision 可以使用不同的验证流程和工具链配置。

## 6. Run Creation Workflow

统一 New Run 流程：

1. 选择 Project。
2. 选择 Design。
3. 选择 Design Revision。
4. 选择验证流程。
5. 校验所需 RTL 文件、Top Module、Constraints 和配置。
6. 生成固定 Run Snapshot Binding。
7. 申请资源。
8. 创建 Run、Stage、Job。
9. 进入统一分布式调度系统。

如果用户从 Canvas 发起 Run，默认选择当前已保存的 Revision；存在未保存修改时，必须明确提示用户先保存或提交 Revision。

如果用户从 Overview 或 Runs 页面发起 Run，必须允许选择历史 Revision。

## 7. RTL 文件和 Artifact 管理

必须区分：

- Canvas Draft Files
- Committed Design Revision Files
- Run Input Artifacts
- Execution Output Artifacts
- Authoritative Result Artifacts

Design Revision 输入文件应当具有不可变身份和内容哈希。

Run 创建时，将必要输入固定到可复现的 Snapshot 或不可变 Artifact 引用。

禁止 Run 依赖用户本地文件路径或 Canvas 临时状态。

必须兼容现有 ArtifactStore 和 MinIO。

## 8. Design 与 Execution Provenance

建立完整来源链：

DesignProject → Design → DesignRevision → Run → Job → Attempt → Execution → Artifact → Manifest。

任意 Netlist、Waveform、Formal Proof 或 Report，都必须能够反向追溯：

- 来源 Design
- 来源 Revision
- RTL Snapshot Hash
- Run
- Attempt
- Execution
- Worker
- Toolchain Version
- Runtime Identity
- Artifact SHA-256

禁止出现无法确定来源版本的正式验证产物。

## 9. Overview / Canvas / Runs 产品职责

统一产品入口和页面职责：

Overview：项目总览、设计状态、最近 Run、验证统计、最新权威结果。

Canvas：RTL 设计、文件编辑、模块管理、连接关系、Draft 保存、Revision 管理。

Runs：Run 创建、执行状态、历史记录、Attempt、执行详情。

Execution Explorer：每次 EDA 工具调用及其日志、资源和运行环境。

Results / Artifacts：Manifest、Netlist、Reports、Waveform、Proof 和下载。

Regression：跨 Revision、跨 Run 的历史验证和结果比较。

禁止在 Overview、Canvas、Runs 中重复实现相互冲突的任务状态和设计数据。

## 10. Revision Comparison

设计并评估 Revision Diff 能力。

至少支持：

- RTL 文件差异
- Module 增删
- Port 变化
- Hierarchy 变化
- Constraints 变化
- Configuration 变化
- Snapshot Hash 比较

Revision Comparison 与 Regression Comparison 应区分
```

## [Q159] jsonl-line 383  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规范」在本阶段被 IMMUTABLE 的"仅实现等待统一授权"覆盖而未执行。
- 只读模式下 GetPro
```

## [Q160] jsonl-line 384  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描">
本条是《Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定》的实现机制补充（约定本身以该条为准，此处不复述分层结论与 fail-closed 策略）：

1. **rebuild_index 机制**：MySQL 表可随时丢弃并从 MinIO 重建。每个版本目录下存有 `meta.json`（`<run_id>/<name>/vNNNN/meta.json`），配合 `MinioArtifactBackend.list_prefix()` + `ArtifactStore.rebuild_index(run_id)` 完成无损恢复；Protocol 中 `list_prefix` 为可选能力，未实现时 rebuild 返回明确 ConfigurationError。

2. **写入路径 put_bytes()**：版本分配(`_allocate_version` 起点取 max(本地最大序号, 索引最大序号)，由 `Path.mkdir()` 原子竞争做跨进程仲裁)→ `_guard_indexed_version` 预检 → 本地内容+meta.json → MinIO 内容+meta.json → `MySQLArtifactIndex.record()` 幂等登记（仅 ER_DUP_ENTRY=1062 回查 checksum，一致视为重放、不一致抛 ArtifactIntegrityError）。写锁粒度为 per-(run_id, name) 分桶。

3. **读取反直觉点**：`versions()` / `manifest()` 直接返回 MySQL 结果、**不回退本地文件系统扫描**。若历史运行未迁移至 MySQL，即使 MinIO 有数据，API 仍返回空列表（前端显示"运行成功但零产物"），必须靠 rebuild 入口恢复——而该入口目前无公开 API/CLI/Make
```

## [Q166] jsonl-line 412  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MyS
```

## [Q168] jsonl-line 426  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8ea7e96c-ffa0-4af3-8245-c92f2e2e5a24" title="v2 阶段级续跑与跨 run 产物检索六项收口">
## Task description
- Core requirement: 在 chipdesign-agent 上把"查 MySQL 展示中间产物 + 前端打开查看 + 就地重跑这一块并修改"这条需求做完整，随后按用户列出的六点依次实现：① 续跑 run 在界面上看不出只跑了一部分；② 不能改 Specification/需求文本；③ 不能只重跑单个 EDA 阶段；④ RTL 编辑只支持单文件 ≤64 KiB；⑤ 没有跨 run 产物检索；⑥ 失败 run 缺少到 RTL 的修复联动。
- Task background: v2 已有 /v2/runs/{id}/artifacts（minio+mysql 模式下 manifest() 直查 MySQL 索引）与 ArtifactTable 预览；上一轮交付了 POST /v2/runs/{id}/rerun 与 prepare_resume 装配期校验，但报告 partial/resumed_from 只在导出包里，界面零渲染；eda 入口会重跑全部已启用 EDA 阶段且仿真前置门禁读的是本轮空记录。

## Execution process
1. app/workflow/v2/schemas.py：ResumeRequestV2 / ResumedFromV2 增加 eda_stages（仅 eda 入口、非空、去重、必须是 options 已启用集合的子集），resumed_required_stages(options, stage, eda_stages) 支持收窄，delivery_gate 按收窄后的集合判 PASSED。
2. app/workflow/v2/services.py：prepare_resume 计算并校验 selected_eda，ResumePlanV2 携带 eda_stages 并写入 resumed_from 溯源。
3. app/workflow/v2/graph.py：initial_state_v2 在续跑时注入 base 的 specification/rtl/dependency_manifest，并把 eda_stages 收窄写入初始 State；START 边按 services.resume_plan.stage 直接落到入口节点。
4. app/workflow/v2/nodes.py：修掉既有缺陷——design 节点此前完全不消费 request.rtl，registered/inline 且无 LLM 时必抛 DesignGenerationError；改为 pending_candidate > state.rtl(续跑注入) > request.rtl.artifact > LLM 生成四级优先，source 分别标 debug_candidate / resume_rtl / request_rtl。
5. app/workflow/v2/nodes.py：新增 _eda_resume_simulation，eda 入口且本轮无 history 时改读 base 报告 final_stages() 的 visible/hidden 证据（重新校验 status/checksum/通过计数），不再假装本轮仿真通过；_decide_status 传 eda_stages。
6. app/models/coverage.py：修掉 round-trip 缺陷——CoverageMetric.percent 与 CoverageFile.uncovered_* 是 computed_field，落盘 JSON 再 model_validate_json 会被 extra="forbid" 拒绝，任何带覆盖率的 run 走到 finalize 即 ValidationError；加 before-validator 丢弃派生键后由字段自动重算（保持 forbid 语义，不放宽成 ignore）。
7. app/api/v2/{schemas,service,runner}.py：V2RerunRequest/V2ResumeInput 增 eda_stages；service.rerun 把载荷构造处的 pydantic ValidationError 包成 InvalidRequestError（此前 registered RTL 会让端点抛 500）；runner._resume_request 从 base report 读 requirement/spec/options 并继承 llm_mode。
8. app/api/v2/{schemas,service,app}.py：新增 GET /v2/artifacts?q=&kind=&limit=&runs=，用 records(limit=runs+1) 判断窗口外是否还有 run，返回 items/total/scanned_runs/scanned_limit/truncated；不建全局索引，逐 run 调 manifest()。
9. 前端：RunDetailPage 按 report.resumed_from 渲染 partial 徽标并在页头事实行与 Verdict 段各给一条 base run 链接；RerunPanel 只读展示继承的需求 + 克隆改需求链接、收集 RTL Artifact 名多于一个即禁用内联编辑并列出文件名、eda 入口给出固定顺序的阶段勾选（全不勾禁用提交）；新增 pages/ArtifactsPage.tsx(/artifacts)、components/FailureFixLinks.tsx、client.searchArtifacts/rerunRun、types 的 ResumeStage/RerunRequest/ResumedFrom/EdaStageName。
10. 测试补齐并实跑：tests/unit/test_v2_resume.py 新建 18 例纯契约；test_workflow_v2_workflow.py 追加 5 例续跑闭环（含 eda 只重跑 coverage 一例，需 FakeEdaStages 与 _services(run_id=/eda= 参数）；test_api_v2.py 追加 5 例 rerun HTTP（404/202 继承/inline+options/422/未终态拒绝）与 2 例 artifacts 检索。

## Related files
- /app/workflow/v2/schemas.py
- /app/workflow/v2/services.py
- /app/workflow/v2/graph.py
- /app/workflow/v2/nodes.py
- /app/models/coverage.py
- /app/api/v2/service.py
- /app/api/v2/app.py
- /web/src/components/RerunPanel.tsx
- /web/src/pages/ArtifactsPage.tsx
- /web/src/pages/RunDetailPage.tsx

## Notes
- 两处缺陷都是"只有真跑到那条路径才暴露"：design 节点忽略 request.rtl（registered 默认分支本就跑不通）、computed_field 与 extra="forbid" 冲突导致覆盖率报告回读即炸。写门禁/回读类代码时必须实际走一遍序列化-反序列化，不能只看模型定义。
- 前端调用后端契约时不要顺手引用不存在的字段：ArtifactRef 类型里没有 uri，typecheck 才拦下；同理 RerunPanel 里 report 的 null 收窄在提前 return 之后并不生效，需显式 if (report !== null)。
- 测试夹具之间会互相污染：vi.
```

## [Q171] jsonl-line 432  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ef0d401f-f9e9-48fb-9e6f-2074c45815ea" title="PowerShell 调 wsl 时引号/变量/管道被剥离致探测假阴性">
Bug class: Windows PowerShell 调 `wsl bash -lc '…'` 时，单引号内的管道符 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真（模式串被当命令执行、脚本截断、终端卡在续行提示 `>>`）。

Root cause: PowerShell 给 wsl.exe 重组命令行时不做字面透传。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 被替换成空串；③ 带反引号的 Select-String 一行命令直接让终端进入 `>>` 续行。

Fix pattern: 跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件（`bash <script>`），脚本里再自由使用管道、`$()`、循环；只回显行数或尾部几行。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志；`pgrep -f` 会匹配自身，核实进程用落盘 ps 输出。终端一旦出现 `>>` 续行，发送 `echo reset` 退出。

Reusable lesson: 不要依据含管道/`$()`/反引号的 `wsl bash -lc` 一条命令的空输出或 command-not-found 断定目标进程不存在或命令失败；改为脚本文件 + 日志文件两段式。适用于 Windows PowerShell + WSL2 的任何远程 shell 探测；不适用于原生 Linux bash 会话。
</memory>
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell调wsl的引号与变量展开及PATH空格陷阱">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 有四类引号/插值陷阱：

1) 外层用双引号时 PowerShell 会先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`，纯命令场景应改用单引号外层。
2) 读取环境变量时同理：`bash -lc "echo $DISPLAY"` 会被 PowerShell 先插值成空串，输出 `DISPLAY=`，从而被误判为"WSL 里没有图形会话"。查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 命令里需要内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 并让内层引号失真，实测改为「外层双引号 + 内层单引号」（代码中不出现 `$`）可正常执行；超过 500 字符或需多行的探测逻辑应落成 `scratch/tools/*.py|sh` 再 `bash <绝对路径>` 执行。
4) 即便用单引号，若脚本里 `export PATH="$HOME/.local/bin:$PATH"`，继承的 PATH 含 `Program Files`、`(x86)`、空格时 bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。

含管道符的探测另有独立故障形态（竖线被剥离致 grep 模式串被执行），见「PowerShell 调 wsl 的管道被剥离致进程探测假阴性」。（来源：Bash）
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4
```

## [Q172] jsonl-line 434  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK
```

## [Q175] jsonl-line 453  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q177] jsonl-line 457  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 make v2-serve PYTHON=~/.venvs/cda/bin/python`（WSL 下从 /mnt/c/... 仓库根执行；make 位于 ~/.local/eda/bin/make）。关键点：① 隔离模式由进程启动时的环境变量固定，无法从外部注入，改配置只能重启进程；API 提交恒按不可信输入处理，未设 `EDA_ISOLATION=docker` 时 health 显示 `isolation.effective=none`，此时 `POST /v2/runs` fail-closed 返回 503，而 Dashboard/Runs 只读页面仍正常。② Docker 镜像必须用 `cda-eda:6.9`，`cda-eda:6.8` 缺 pydantic 会在 docker 仿真时报 ModuleNotFoundError。③ CORS 生效验证：带 Origin 发 OPTIONS 预检应返回 200 且含 access-control-allow-origin/methods，实际 GET 响应还应 expose X-Artifact-Checksum/X-Artifact-Version/X-Export-Package。④ 请求体 `options.trace_format` 默认 `none`（不产波形），须显式传 `"trace_format":"vcd"` 才生成 dump.vcd；传 `fst` 触发 UnsupportedToolError 使该次运行失败。⑤【阶段四修正】运行状态库已从 SQLite(runs/v2/api.sqlite3) 迁移到 MySQL platform_runs，CHIPDESIGN_V2_STATE_DB 不再被读取，重启不再对旧 SQLite 做 INTERRUPTED 标记；MySQL 侧的遗留活动记录恢复语义以新代码为准，引用本条时勿再假定存在 SQLite 状态副作用。
</memory>
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 waves 在 cocotb_runner.py 追加 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd`。
7. C-6 断言两次修正：初版按 `$2==p || index($2,p"/")` 过滤漏掉子挂载；WSL 下父目录存在但仅含通往挂载点的名字，故改为断言 PARENT_LIST/HOST_H
```

## [Q178] jsonl-line 458  (命中: Sandbox, Lease, Canvas)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\PROGRESS.md
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Wednesday, November 25, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# ChipDesign：统一 Design-to-EDA 执行架构与端到端闭环改造

## 0. 总体目标

本次不再将 V2 和 Enterprise 作为两套长期并存的产品执行体系。

V2 是历史遗留实现，Enterprise v3 已经完成 Design Revision Binding、Snapshot 校验、Worker 创建容器前校验、只读输入挂载和真实 Docker 验收。

现在需要以已经验收的企业 v3 安全执行机制为基础，将整个应用统一到一套 Design-centric Execution Architecture。

最终目标：

用户在 Canvas 编辑 RTL
→ 保存 Draft
→ 提交不可变 Design Revision
→ 选择 Revision
→ 创建逻辑 Run
→ 执行 Workflow
→ 创建 Stage / Job / Attempt
→ Worker 获取任务
→ Docker Sandbox 执行 EDA 工具
→ Execution 记录每次工具调用
→ Artifact / Manifest 持久化
→ Results 展示验证结果
→ Regression 对比历史结果。

要求一次完成架构统一、代码改造、前端接线、历史 V2 迁移或兼容处理、测试与验收。

本次不是只新增一个 Run 按钮，也不是只修改 API 路由，而是要消除 V2 与 Enterprise 在产品入口、领域模型和执行生命周期上的长期分裂。

## 1. 实施前完整审计

先审计当前代码和 PROGRESS.md，确认 P2-B 实际交付状态。

重点审计：

1. V2 Run 创建、执行、状态管理、报告和 Artifact 路径。
2. Enterprise v3 Job 创建、Worker 调度、Attempt、Execution、Artifact 路径。
3. Design、Draft、Revision、Snapshot、RunDesignBinding。
4. Canvas 的保存、提交、历史版本和恢复机制。
5. Overview、Design、Canvas、Runs、New Run、Run Detail、Results 页面。
6. Workflow、Stage、Job、Attempt 的现有实现。
7. Docker 容器生命周期、Worker Lease、Heartbeat、Fencing。
8. MySQL、Redis、MinIO、ArtifactStore 和 Regression 存储。
9. 全部调用 V2 API 的前端组件、后台任务、测试和外部调用方。
10. 已有迁移脚本、数据库唯一约束和历史数据。

输出 V2 → Unified Execution 的迁移映射，标明：

- 可直接复用的能力。
- 需要迁移的能力。
- 需要重构的能力。
- 可以废弃的代码。
- 必须保留的外部兼容接口。
- 无法自动迁移的历史数据。

不得仅凭目录名称或文档推断代码现状，必须核对真实调用链。

## 2. 统一领域模型

建立唯一权威领域关系：

Workspace / Project
→ Design
→ DesignRevision
→ Snapshot
→ RunDesignBinding
→ Logical Run
→ Workflow
→ Stage
→ Job
→ Attempt
→ Execution
→ Artifact
→ Manifest
→ Result
→ Regression。

明确各实体职责：

### Design / Revision

- Design 是持续演进的设计对象。
- Draft 是可修改的工作状态。
- Revision 是已提交的不可变设计版本。
- Snapshot 是 Revision 的确定性输入内容。
- Snapshot Hash 是设计输入身份。
- Revision 不允许原地覆盖。
- 恢复历史版本必须创建新 Revision。

### Run

Run 是一次完整的设计验证或 EDA 工作流，不再等同于一次工具调用或一个 Docker Job。

Run 创建时必须固定：

- Design ID。
- Revision ID。
- Snapshot ID / Hash。
- RunDesignBinding。
- 验证流程和配置。
- Toolchain Profile。
- 资源申请及审批信息。

Run 创建后不再读取 Design Head、Canvas Draft 或可变仓库工作树。

### Workflow / Stage / Job

- Workflow 描述一次 Run 的完整执行流程。
- Stage 表示流程中的逻辑阶段。
- Job 表示可调度的执行单元。
- 一个 Stage 可以有一个或多个 Job。
- Job Attempt 表示 Job 的一次具体执行尝试。
- Execution 表示一次具体 EDA 工具调用。

必须区分 Run、Job、Attempt 和 Execution，禁止混用状态和身份。

## 3. 统一执行内核

以 Enterprise v3 已验收的安全执行能力为统一执行基础。

统一所有执行请求进入同一个 Orchestration 层，再由统一 Runtime Adapter 执行。

目标结构：

API
→ RunService
→ WorkflowOrchestrator
→ StageScheduler
→ JobScheduler
→ AttemptManager
→ Worker
→ RuntimeAdapter
→ Docker Sandbox
→ EDA Tools。

V2 原有能力必须迁移到统一执行模型：

- V2 Run 创建接口不能再拥有独立的执行状态机。
- V2 Runner 不能再直接绕过统一 Job / Attempt / Execution 生命周期。
- 原 V2 的 EDA 命令执行逻辑应提取为可复用的 Runtime Adapter 或 Tool Executor。
- 已有 Enterprise Docker 安全机制必须继续复用。
- 不允许为了兼容旧代码而维护两套独立的 Artifact 和状态管理体系。

可以保留不同底层 Runtime Adapter，例如：

- Disposable Container Adapter：一次工具调用使用独立容器。
- Managed Job Container Adapter：一次 Job Attempt 使用受管理容器。

但它们必须共享统一的 Run、Job、Attempt、Execution、Artifact、Manifest 和权限模型。

具体容器生命周期由 Runtime Profile 决定，不能通过两个独立产品 API 暴露给用户。

## 4. 统一 Design-to-Run 入口

在前端建立唯一的设计级 Run 创建流程。

### Design / Canvas

用户可以：

- 创建 Design。
- 编辑 RTL 文件。
- 管理模块与文件。
- 保存 Draft。
- 查看已提交 Revision。
- 比较 Revision。
- 从历史 Revision 恢复并创建新 Revision。
- 选择 Revision 发起 Run。

### New Run

用户必须选择：

1. Design。
2. 已提交 Revision。
3. 验证流程或 Workflow Profile。
4. Top Module（如该流程允许用户指定）。
5. 必要的约束和验证配置。
6. 资源 Profile（如果当前产品允许选择）。

提交前展示完整输入摘要。

默认选中当前已提交 Revision，但绝不能将未提交 Draft 直接作为正式执行输入。

创建成功后跳转到 Run Detail。

### Run Detail

统一展示：

- Design / Revision。
- Snapshot Hash。
- Run 状态。
- Workflow 状态。
- Stage 列表。
- Job 状态。
- Attempt 历史。
- Executio
```

## [Q180] jsonl-line 461  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8ea7e96c-ffa0-4af3-8245-c92f2e2e5a24" title="v2 阶段级续跑与跨 run 产物检索六项收口">
## Task description
- Core requirement: 在 chipdesign-agent 上把"查 MySQL 展示中间产物 + 前端打开查看 + 就地重跑这一块并修改"这条需求做完整，随后按用户列出的六点依次实现：① 续跑 run 在界面上看不出只跑了一部分；② 不能改 Specification/需求文本；③ 不能只重跑单个 EDA 阶段；④ RTL 编辑只支持单文件 ≤64 KiB；⑤ 没有跨 run 产物检索；⑥ 失败 run 缺少到 RTL 的修复联动。
- Task background: v2 已有 /v2/runs/{id}/artifacts（minio+mysql 模式下 manifest() 直查 MySQL 索引）与 ArtifactTable 预览；上一轮交付了 POST /v2/runs/{id}/rerun 与 prepare_resume 装配期校验，但报告 partial/resumed_from 只在导出包里，界面零渲染；eda 入口会重跑全部已启用 EDA 阶段且仿真前置门禁读的是本轮空记录。

## Execution process
1. app/workflow/v2/schemas.py：ResumeRequestV2 / ResumedFromV2 增加 eda_stages（仅 eda 入口、非空、去重、必须是 options 已启用集合的子集），resumed_required_stages(options, stage, eda_stages) 支持收窄，delivery_gate 按收窄后的集合判 PASSED。
2. app/workflow/v2/services.py：prepare_resume 计算并校验 selected_eda，ResumePlanV2 携带 eda_stages 并写入 resumed_from 溯源。
3. app/workflow/v2/graph.py：initial_state_v2 在续跑时注入 base 的 specification/rtl/dependency_manifest，并把 eda_stages 收窄写入初始 State；START 边按 services.resume_plan.stage 直接落到入口节点。
4. app/workflow/v2/nodes.py：修掉既有缺陷——design 节点此前完全不消费 request.rtl，registered/inline 且无 LLM 时必抛 DesignGenerationError；改为 pending_candidate > state.rtl(续跑注入) > request.rtl.artifact > LLM 生成四级优先，source 分别标 debug_candidate / resume_rtl / request_rtl。
5. app/workflow/v2/nodes.py：新增 _eda_resume_simulation，eda 入口且本轮无 history 时改读 base 报告 final_stages() 的 visible/hidden 证据（重新校验 status/checksum/通过计数），不再假装本轮仿真通过；_decide_status 传 eda_stages。
6. app/models/coverage.py：修掉 round-trip 缺陷——CoverageMetric.percent 与 CoverageFile.uncovered_* 是 computed_field，落盘 JSON 再 model_validate_json 会被 extra="forbid" 拒绝，任何带覆盖率的 run 走到 finalize 即 ValidationError；加 before-validator 丢弃派生键后由字段自动重算（保持 forbid 语义，不放宽成 ignore）。
7. app/api/v2/{schemas,service,runner}.py：V2RerunRequest/V2ResumeInput 增 eda_stages；service.rerun 把载荷构造处的 pydantic ValidationError 包成 InvalidRequestError（此前 registered RTL 会让端点抛 500）；runner._resume_request 从 base report 读 requirement/spec/options 并继承 llm_mode。
8. app/api/v2/{schemas,service,app}.py：新增 GET /v2/artifacts?q=&kind=&limit=&runs=，用 records(limit=runs+1) 判断窗口外是否还有 run，返回 items/total/scanned_runs/scanned_limit/truncated；不建全局索引，逐 run 调 manifest()。
9. 前端：RunDetailPage 按 report.resumed_from 渲染 partial 徽标并在页头事实行与 Verdict 段各给一条 base run 链接；RerunPanel 只读展示继承的需求 + 克隆改需求链接、收集 RTL Artifact 名多于一个即禁用内联编辑并列出文件名、eda 入口给出固定顺序的阶段勾选（全不勾禁用提交）；新增 pages/ArtifactsPage.tsx(/artifacts)、components/FailureFixLinks.tsx、client.searchArtifacts/rerunRun、types 的 ResumeStage/RerunRequest/ResumedFrom/EdaStageName。
10. 测试补齐并实跑：tests/unit/test_v2_resume.py 新建 18 例纯契约；test_workflow_v2_workflow.py 追加 5 例续跑闭环（含 eda 只重跑 coverage 一例，需 FakeEdaStages 与 _services(run_id=/eda= 参数）；test_api_v2.py 追加 5 例 rerun HTTP（404/202 继承/inline+options/422/未终态拒绝）与 2 例 artifacts 检索。

## Related files
- /app/workflow/v2/schemas.py
- /app/workflow/v2/services.py
- /app/workflow/v2/graph.py
- /app/workflow/v2/nodes.py
- /app/models/coverage.py
- /app/api/v2/service.py
- /app/api/v2/app.py
- /web/src/components/RerunPanel.tsx
- /web/src/pages/ArtifactsPage.tsx
- /web/src/pages/RunDetailPage.tsx

## Notes
- 两处缺陷都是"只有真跑到那条路径才暴露"：design 节点忽略 request.rtl（registered 默认分支本就跑不通）、computed_field 与 extra="forbid" 冲突导致覆盖率报告回读即炸。写门禁/回读类代码时必须实际走一遍序列化-反序列化，不能只看模型定义。
- 前端调用后端契约时不要顺手引用不存在的字段：ArtifactRef 类型里没有 uri，typecheck 才拦下；同理 RerunPanel 里 report 的 null 收窄在提前 return 之后并不生效，需显式 if (report !== null)。
- 测试夹具之间会互相污染：vi.stubG
```

## [Q181] jsonl-line 463  (命中: Lease, Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\统一设计执行闭环_feeb287c.md" lines="1-75">
     1→# ChipDesign 统一 Design-to-EDA 执行实施计划
     2→
     3→## 审计结论与迁移映射
     4→
     5→源码调用链与既有执行证据已分别核对；`PROGRESS.md:5996–6023` 的旧未绑定作业前置拒绝、旧 FIFO 7 失败／新版 7 通过是 **P2-B 基线**，不算本次验收。只读 test 库实查：14 条 V2 Run（7 PASSED、7 BLOCKED）、0 条 legacy scope 映射、4 个 Design、6 个 Revision、4 个绑定、6 个已终态 Job、5 个 Attempt、3 个 Execution、410 条 Artifact 索引。保护这些记录和对象，不能清库或覆盖。记录数不是迁移成功或对象完整性的证明。
     6→
     7→| 现状与真实入口 | 复用／迁移／退役 |
     8→|---|---|
     9→| V2 `app/api/v2/app.py` 的提交、续跑 → `V2RunManager` 单线程池 → `runner.py` → `workflow/v2/graph.py`、`nodes.py`、`eda.py`；`MySqlRunStore` 写 `platform_runs`，报告和产物经 ArtifactStore | 复用验证包、真实结果解析、依赖指纹、导出和报告投影；把阶段规则和工具调用迁入统一内核。退役产品线程池、直接调用 V2 Runner 和启动时扫描/改写旧状态的路径。归档表可读，不再作为新 Run 状态来源。 |
    10→| 企业 `api/v3/execution.py` → `scheduling/queue.py` → `worker.py` → `serve.py`／`design_jobs.py` → `sandbox/executor.py`／`controller.py` → ArtifactStore；当前 `run_id=job_id`，未形成逻辑 Run，普通取消只覆盖排队作业 | 复用 MySQL Job/Attempt、配额、事件、绑定三键、控制器、容器前核验与证据校验。补齐 DAG、运行中取消、Attempt 接管、逐工具 Execution、权威发布。既有 `/jobs` 降为同一提交服务的单阶段兼容入口。 |
    11→| `app/design/service.py`、`store.py`、`binding.py` 与 `api/v3/designs.py` 已实现快照/草稿 CAS/提交/只读验字节；恢复当前只写 Draft；旧表 `UNIQUE(design_id,snapshot_hash)` | 复用哈希、绑定、草稿、Diff、索引重建。分离 Revision 身份和内容身份；恢复提交生成新 Revision。 |
    12→| `web/src/App.tsx`、`api/client.ts` 及 Dashboard、Designs、Runs、NewRun、RunDetail、Artifacts、Rerun、Settings 能力、Canvas AI 建议仍使用 V2；`BlocksPage` 的草稿主要在 IndexedDB／localStorage；`api/enterprise.ts` 已有 scoped Job、SSE、日志、指标与下载 | 迁移到一个 workspace client 和设计级运行入口。复用现有组件与 scoped 会话/CSRF；移除产品侧 V2 回退及重复执行面板。 |
    13→| `workflow/v2/cli.py` 的 run/ladder/serve、Make/脚本、HTTP 契约测试及离线评测；未观察到生产用户，仓库扫描不能证明外部没有调用者 | 产品型 CLI/脚本切统一 API，显式 scope 和 Revision；report/export 保留历史兼容。保留不写产品权威状态的离线评测/工具与原有断言，不作为备用产品内核。固定协议测试覆盖历史读和新版显式绑定提交。 |
    14→| MySQL `artifacts` 索引＋MinIO 字节；`app/regression/diff.py` 现读旧绑定/报告/依赖，`app/persistence/regression_store.py` 仍有 SQLite 批次/基线；未查到 Redis 运行依赖 | 保留一套 ArtifactStore；MySQL 成为统一 Regression 权威，SQLite 只读导入/归档。不增加 Redis，不从 MinIO 枚举或本地缓存推断成功。 |
    15→
    16→## 统一契约与依赖图
    17→
    18→```text
    19→A 库存保护/备份 → B Revision、Run 模型与历史映射 → C DAG、队列和 Attempt
    20→C → D Runtime、Execution 与权威证据发布 → E scoped API、权限与 V2 适配
    21→D → G Regression → F Web 结果与历史对比
    22→E → F Canvas、New Run 与统一运行页面
    23→B + C + D + E + F + G → H 真实故障、Docker、浏览器与全量验收 → 关闭旧产品执行入口
    24→```
    25→
    26→每阶段仅使用本地环境，先跑针对性测试并追加 `PROGRESS.md`（命令、退出码、原始证据、未完成项）。全部阶段属同一个交付；未通过总验收不标完成。权限/安全协议必须变更、需要不可逆迁移或无法无损恢复时先暂停说明；不将未验收开关用于现有开发记录。
    27→
    28→## A｜库存保护、备份与回滚
    29→
    30→- 在现有开发 test profile 只读清点表、历史身份映射、对象引用/校验、活动任务与迁移 checksum；用运行前库存为对账基准，不把当前行数写死成测试断言。不读取或输出密钥。以 test/scratch 名称和 profile 双守卫建立本次专用测试库/桶或隔离前缀；只在副本/合成夹具上写入、故障注入、恢复和回滚，不跑 `db-reset` 或 `minio-clear` 针对现存数据。
    31→- 扩展 `app/persistence/migrate.py`、`schema.py`：先生成数据库元数据和对象清单备份（表/行数、稳定 ID、对象版本与 SHA-256），用一致性快照或停写副本生成；回放到独立 scratch 并逐条对账。重跑、部分 DDL、重复行及缺对象须有显式结果。新 DDL 独立追加、检查点可重入；MySQL DDL 隐式提交，不声称事务能撤销它。
    32→- 切换前回滚关闭统一写入/读投影闸门，保留新增表和对象；切换后先停新写、收敛活动任务、保全增量，通过备份恢复到独立环境并对账，或前向修复再启用。兼容服务可只读降级，但不得恢复独立 V2 工具执行。回滚不删除旧表、不清共享数据；无损验证是重新开放写入条件。生产切换门禁只写运维要求，不执行也不阻碍本次验收。
    33→
    34→## B｜Revision 账本、逻辑领域模型与历史迁移
    35→
    36→- `app/persistence/platform_db.py` 只追加新迁移；既有迁移 checksum、表列和历史 ID 不变。在 `app/design` 引入唯一 Revision ledger 与 head 指针，原 Revision/Head 原样校验并导入，切换后旧版本账本只读。唯一 `(design_id,seq)`，区分普通提交的内容幂等键与恢复操作幂等键；`snapshot_hash` 本身可重复。恢复先核对来源与 Draft CAS，显式确认后在同一数据库事务写新 Revision、`restored_from`、派生索引和 head；同内容复用已有文件引用，用新 Revision 的真实身份生成不可变 manifest。继续支持旧 restore-to-draft 兼容操作，但只有提交才改变 head；正式恢复流程不会把 draft 当 revision。
    37→- 建立独立 `LogicalRun`、固定版 `Workflow`、`Stage`、依赖边及 job 关联；复用 `platform_jobs`、`platform_attempts`、容器记录与现有 binding 表，新增 scoped Worker 会话/Attempt 租约、逐工具 Execution、权威 Manifest 指针、历史身份映射。Run 固定 scope、design/revision ID、snapshot hash、binding、workflow/profile 版本与配置、批准工具链、请求与批准资源；实际镜像/工具版本是观测字段。顶层模块、RTL、约束和验证配置属于不可变快照；可选 Top 必须是
```

## [Q191] jsonl-line 484  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- 核心需求：按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- 任务背景：原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Task overview
部分完成：工作台改造与 P0 收口已完成，typecheck exit 0、vitest 9 files / 69 tests 全通过、build 成功（CSS 14.50 kB、JS 270.71 kB）；浏览器实测 7 项通过且抓到 4 个真实缺陷并修复。仍未做且有明确理由：回归基线界面（后端 /v2/regression/* 已有但前端零引用）、SSO/项目权限/服务端筛选（需改后端契约）、窄屏与 Copy id 无证据、未 git commit。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q192] jsonl-line 488  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q193] jsonl-line 489  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="6c2fdb42-65bd-4ee6-95c8-465c700a2bd8" title="v2 前端启动展示与 Docker 隔离波形产出验证闭环">
## Task description
- Core requirement: 打开前端查看效果；回答"持久化 Phase 7 是否未实现导致前端无法正确展示"与"为什么看不到波形图"；按用户引用的路径实际打通"配好 EDA_ISOLATION → 提交 trace_format=vcd 的运行 → 下载 waveform"。
- Task background: web/ 前端（React+Vite）此前只做过 typecheck/单测/build，从未对真实后端做端到端验收；v2 API 以 `make v2-serve` 裸启动时 `isolation.effective=none`，POST /v2/runs 会 fail-closed 返回 503；服务端 trace_format 默认 none 不产波形。

## Execution process
1. 起前端：PowerShell 侧 `cd web; node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" run dev` → VITE v8.3.8 ready in 203 ms，http://localhost:5173（探测 8000 端口确认后端未起，如实告知看到的是 TokenGate 之外的"Cannot reach the API"设计行为而非前端故障）。
2. Phase 7 判定（只读证据链）：PROGRESS.md 第 1724-1726 行原文为"（未开始；MySQL / MinIO / 商业 EDA（P2）。只做接口与未配置状态，不得伪造可用。）"；app/ 全仓 grep `MYSQL_DSN|MINIO_ENDPOINT|minio|mysql` → 0 命中，即 .env.example 里那 4 个变量设了也被静默忽略（是"没实现"而非"连不上"）。
3. 澄清 v2 持久化其实已实现且不走 Phase 7：状态层 `app/api/v2/store.py` 的 V2RunStore（SQLite，user_version=1，默认 runs/v2/api.sqlite3）+ 产物层 `app/storage/artifact_store.py` 的 ArtifactStore（本地 FS，布局 artifacts/<run_id>/<name>/v0001/<filename>，带 version+checksum）；`ArtifactRef.uri` 只是逻辑标识 `artifact://...`（app/models/artifacts.py:82-89），浏览器打不开，web/src 里 uri 仅出现在类型定义与测试 fixture，取文件一律走 `/v2/runs/{id}/artifacts/{name}?version=N` + Bearer → 结论：后端换 MinIO 或留在本地 FS 对前端零影响，前端展示不受 Phase 7 阻塞。
4. 波形三层定界（全部落到文件行号）：① 当时 runs.total=0 无任何记录，且 effective=none 使提交必 503；② app/workflow/v2/schemas.py:64 trace_format 默认 "none"、:147-150 
```

## [Q200] jsonl-line 505  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="6adee3c6-ee2b-4837-96fb-7f111fca53b9" title="Phase 9/10/11 形式化、回归体系与四种新设计实现">
## Task description
- Core requirement: 在"只实现功能、不运行任何测试/验证/探测、不删除不清理"的硬约束下，顺序完成 Phase 9（SVA bind + .sby + sby.py + 环境探测写入 COMPAT.md）、Phase 11（failure_context.json 采集、DebugContext 不得泄漏 bug 与隐藏测试信息、SQLite regression_store、regress 脚本、flaky 检测、baseline 管理）、Phase 10（L1 异步 FIFO / L2 APB / L3 UART+SPI / L4 AXI-Lite 各自的 spec.yaml、独立参考模型、RTL、cocotb 测试、隐藏测试、至少 2 个 bug 样本）。
- Task background: 项目原有 examples/fifo 单设计；E1.7 契约与既有受保护文件、样本、隐藏测试、mutants 冻结不可改；需要把仿真/覆盖率/形式化/回归拆成可重定位、可隔离的多设计体系。

## Execution process
1. Phase 9：新增 examples/fifo/formal/{fifo_sva.sv,fifo_bmc.sby,fifo_prove.sby,fifo_cover.svy}（bind 方式挂接，不改 fifo.sv 与既有测试），app/models/formal.py 定义任务与状态模型，app/tools/eda/sby.py 只从 SBY 原生生成文件读 status（缺失即拒绝，绝不推断），app/tools/eda/formal_environment.py 登记候选工具组合并显式声明"组合尚未锁定"，app/runtime/whitelist.py 增加 sby/yosys 命令位点，scratch/tools/formal.py 为唯一入口，COMPAT.md 回填探测实现路径。
2. Phase 11：新增 app/tools/eda/failure_window.py（最近 32 次采样窗口）、app/tools/eda/waveform.py、app/agent/context/debug_context.py（仅暴露中性 ArtifactRef/checksum/版本别名，bug 名与隐藏测试解析结果一律不进上下文）、app/persistence/regression_store.py（SQLite，建表带 schema 版本校验、禁止覆盖旧 schema）、app/regression/service.py（串行回归 + flaky 检测 + 版本化 baseline）、scripts/regress.py；改 cocotb_runner.py 在执行后、解析 results.xml 之前先落 failure_context.json，缺窗口不补造。
3. Phase 10：为 async_fifo / apb / uart / spi / axi_lite 各新增 spec.yaml、app/models/reference/<design>_model.py 独立参考模型、examples/<design>/rtl/*.sv、verification/<design>_test.py、verification_hidden/<design>_hidden_test.py、bugs/ 两个缺陷样本、Makefile，以及 formal/<design>_sva.sv + <design>_bmc.sby。
4. 新增公共驱动 app/verification/drivers.py（CycleDriver + 采样/断言 recorder）与 app/verification/serial_drivers.py（UART/SPI 串行帧驱动），避免每套测试重复实现时序骨架。
5. 新增 examples/ladder.mk、app/regression/ladder.py、scripts/run_ladder.py、tests/unit/test_ladder_models.py，把多设计多轮次串成单一阶梯入口；改 app/regression/service.py 与 app/tools/eda/sby.py 接入该入口。
6. 每阶段结束只汇报"新增/修改文件清单与设计要点"，全部完成后汇总总清单并停止等待授权。

## Related files
- /app/tools/eda/sby.py
- /app/tools/eda/formal_environment.py
- /app/agent/context/debug_context.py
- /app/persistence/regression_store.py
- /app/regression/service.py
- /app/regression/ladder.py
- /app/verification/drivers.py
- /app/verification/serial_drivers.py
- /examples/axi_lite/rtl/axi_lite.sv
- /scripts/run_ladder.py

## Notes
- UART 短深度 BMC 不等于完整帧证明、CDC 属性不代表亚稳态安全，这些限制必须随资产一起写进汇报，否则形式化"通过"会被误读成签核结论。
- examples/uart 早期考虑过 tx/rx 拆多文件 + .svh include，会引入跨文件依赖与缓存键问题，最终改为单 rtl 文件内顶层包装，bug 样本也各自自带完整实现。
- DebugContext 的防泄漏只能靠"构造时不接受原始产物字符串"实现，事后过滤不可靠；隐藏测试目录只做存在性计数，不解析内容。
- 全程零执行，所有语法/时序正确性均未验证；PowerShell 终端守卫曾把含 rm/rmdir 字样的复合命令直接拦截，因此本轮一律走读写文件工具而非 shell。

## Task overview
partially completed（实现完毕、等待统一测试授权）：Phase 9 打通 SVA bind + 三份 .sby + 只读状态的 sby.py 与环境登记；Phase 11 交付失败窗口采集、防泄漏 DebugContext、SQLite 回归存储、regress 与 ladder 入口、flaky 检测与版本化基线；Phase 10 交付五种设计的 spec/参考模型/RTL/公开与隐藏测试/各两个 bug 样本/Makefile/形式化资产及公共驱动。全部未经运行验证。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码
```

## [Q201] jsonl-line 507  (命中: 不要删, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q202] jsonl-line 509  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="d6c044c6-efd8-4a1b-8e15-445425f436f8" title="E1.5 基线收口、6.8 镜像门禁与 E2 cirfix 全量及输出预算提升">
## Task description
- Core requirement: 收口 E1.5 受控基线登记（debug_policy.py / patches.py 两处语义变化 + mux gate_blocked 计分口径），把 Docker 沙箱镜像固定到 cda-eda:6.8 并让 docker 测试真正执行，跑 E2 cirfix 全量 live 双模型并报双口径 fix_rate，最后把模型输出预算从 16384 提升到 32768。
- Task background: 仓库无 git commit，"受保护清单"是 out/p8_protected_before.json 里 47 个文件的 sha256 快照；镜像 cda-eda:6.5 被误 prune 后本机只剩 6.8，导致 test_docker_isolation.py 默认镜像缺失而静默 skip；E1 pilot 每数据集只跑 10 样本且 mux 从未进入可评阶段。

## Execution process
1. 补接口闸门测试（tests/unit/test_patches.py 39→45）：新增改模块名仍被拒、非 ANSI 下改方向/位宽被拒、重复声明 fail-closed（为此在 patches.py `_extract_non_ansi_ports` 加同名重复检测）、混合风格拒绝；为 mux 样本用 spec.design≠module 名的真实目录做用例。
2. 登记新基线：PROGRESS.md 按"日期/裁决人=用户/原因/两处语义变化+补偿机制+回退方法"记录，明写"判据未变、两处受控变化"而非"契约完全未变"；records-e1-after（133 个 json）备份到 `~/.local/share/chipdesign-agent/baselines/records-e1-after-20261118/` 并生成 sha256 清单（清单自身 sha256 d24159df…），sha256sum -c 双向校验通过。
3. mux gate_blocked 落地：cases.json 加标记 → BenchSample.gate_blocked → metrics.summarize_with_gate_blocked() 产出 fix_rate（剔除挡板）与 fix_r
```

## [Q204] jsonl-line 513  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端React+Vite+TS技术栈与依赖演进">
项目前端（web/）采用 React 18 + Vite + TypeScript，无组件库（不使用 MUI/AntD 等），样式为手写 CSS（styles.css）。运行依赖：react、react-dom、react-router-dom、monaco-editor / @monaco-editor/react（代码与 Diff 视图）、@xterm/xterm（日志终端）。新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。

重要更正：@xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走**自研 Canvas 2D**方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。注意：依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q205] jsonl-line 515  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 waves 在 cocotb_runner.py 追加 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd`。
7. C-6 断言两次修正：初版按 `$2==p || index($2,p"/")` 过滤漏掉子挂载；WSL 下父目录存在但仅含通往挂载点的名字，故改为断言 PARENT_LIST/HOST_HOME_LIST 只允许那一个中间目录名。
8. F 收尾：`pytest tests -q` 488 passed（exit 0）；第一次 `make verify` exit 0；文档/换行修正后复跑 make verify 变红（3 failed, 485 passed），根因是 Docker Desktop 引擎后端 com.docker.backend.exe 退出、`docker info` 退出码 1，非隔离失效；据此给 `_run` 增加 `_fail_if_daemon_lost`（exit 125 或 daemon 报错时显式 pytest.fail 而非空 stdout 断言失败），并新建 BLOCKER-005。

## Related files
- /app/runtime/isolation.py — with_mounts/sandbox_mount_plan/ensure_writable_mounts/容器内 timeout 看门狗
- /app/runtime/process.py — ArgvWrapper 三参签名并传入 timeout_s
- /app/api/workers.py — 沙箱挂载布局接线
- /app/api/app.py — /health 复用真实 mount plan
- /app/tools/eda/cocotb_runner.py — 沙箱内 waves 改写 trace-file
- /tests/integration/test_docker_isolation.py — 10 项逃逸负例
- /tests/integration/docker_checks/*.sh — 容器内探测脚本
- /out/Dockerfile.p65 — 镜像 ENTRYPOINT/CMD 重置
- /docs/security.md — §8.5 真实容器证据与残留风险
- /PROGRESS.md — Phase 6.5 章节

## Notes
- 不能假定 daemon 在整个 CI 周期在线：重复跑资源类压测（fork 到 pids-limit、容器内分配超 memory、超时杀主进程）后引擎可能整体退出，使后续 docker 用例以 connect EOF 变红；汇报必须区分"隔离失效"与"基础设施掉线"。
- 判定"本次是否真跑了 docker 测试"需要三条独立证据：`-m docker` 选中并通过数、全量日志 grep skipped = 0、运行期间证据文件被追加容器内原始输出。
```

## [Q206] jsonl-line 517  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q208] jsonl-line 520  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization
```

## [Q211] jsonl-line 524  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platf
```

## [Q212] jsonl-line 542  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell转发wsl时变量插值与PATH空格导致命令失真">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 有四类引号/插值陷阱：

1) 外层用双引号时 PowerShell 会先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`，纯命令场景应改用单引号外层。
2) 读取环境变量时同理：`bash -lc "echo $DISPLAY"` 会被 PowerShell 先插值成空串，输出 `DISPLAY=`，从而被误判为"WSL 里没有图形会话"。查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 命令里需要内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 并让内层引号失真，实测改为「外层双引号 + 内层单引号」（代码中不出现 `$`）可正常执行；超过 500 字符或需多行的探测逻辑应落成 `scratch/tools/*.py|sh` 再 `bash <绝对路径>` 执行。
4) 即便用单引号，若脚本里 `export PATH="$HOME/.local/bin:$PATH"`，继承的 PATH 含 `Program Files`、`(x86)`、空格时 bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。

含管道符的探测另有独立故障形态（竖线被剥离致 grep 模式串被执行），见「PowerShell转发wsl时管道符被剥离致进程探测假阴性」。（来源：Bash）
</memory>
<memory id="ef0d401f-f9e9-48fb-9e6f-2074c45815ea" title="PowerShell转发wsl时管道符被剥离致进程探测假阴性">
Bug class: Windows PowerShell 调 `wsl bash -lc '…'` 时，单引号内的管道符 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真（模式串被当命令执行、脚本截断、终端卡在续行提示 `>>`）。

Root cause: PowerShell 给 wsl.exe 重组命令行时不做字面透传。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 被替换成空串；③ 带反引号的 Select-String 一行命令直接让终端进入 `>>` 续行。

Fix pattern: 跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件（`bash <script>`），脚本里再自由使用管道、`$()`、循环；只回显行数或尾部几行。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志；`pgrep -f` 会匹配自身，核实进程用落盘 ps 输出。终端一旦出现 `>>` 续行，发送 `echo reset` 退出。

Reusable lesson: 不要依据含管道/`$()`/反引号的 `wsl bash -lc` 一条命令的空输出或 command-not-found 断定目标进程不存在或命令失败；改为脚本文件 + 日志文件两段式。适用于 Windows PowerShell + WSL2 的任何远程 shell 探测；不适用于原生 Linux bash 会话。
</memory>
<memory id="4ab8cef8-88a6-4131-8d69-c93fb986c8d2" title="WSL2+Docker Desktop 容器取证与批量任务的三类静默失败">
Bug class: Windows + WSL2 + Docker Desktop 环境下容器取证与批量长任务的三类静默失败

Root cause:
1. `wsl.exe bash -lc '…'` 外层单引号会被 PowerShell 重新拼装成 `bash -lc "…"`，导致内层任何引号形态都失真：`sh -c "command -v a b"` 在 dash 下只接受单个参数而整体返回非零；`echo /*` 被 WSL 侧 glob 抢先展开成宿主路径；`python3 -c "…(...)"` 的括号触发 `syntax error near unexpected token '('`。表现为"命令看起来没输出"，极易被误读成容器目录为空（实测曾据此误判 `/` 是空目录）。
2. drvfs（/mnt/c）在密集文件 I/O 之后会出现 `getcwd()` 失败，子进程 Python 在 import 阶段抛 `KeyError: 'scripts'` / `FileNotFoundError: [Errno 2]`，而仓库目录实际完好——脚本只在开头 `cd` 一次时，后续每次调用都会踩到。已确认触发源可为 Docker Desktop 对 `/mnt/c` 的 bind mount + 密集 I/O；失效可跨进程（父 bash 的 CWD 也失效，新 Python 解释器启动即 `Fatal Python error: error evaluating path`），目录本身仍可访问，`chdir` 绝对路径能成功。
3. Docker Desktop 引擎停止后，WSL 内 docker CLI 打印 "The command 'docker' could not be found in this WSL 2 distro."，且该调用**退出码为 0**；用 `if docker info >/dev/null; then` 判活会得出"引擎已就绪"的错误结论，真正原因只是 daemon 未运行。

Fix pattern:
- 容器取证一律避开内层 shell：用 `docker run --rm --entrypoint <可执行文件> <image> <args…>` 直接传数组（`ls -la /`、`which a b c`、`python3 -m pip --version`），需要复杂逻辑时把命令落成 `scratch/tools/*.sh|*.py` 再 `wsl.exe bash <绝对路径>` 执行。
- 批量驱动脚本必须在**每次**子任务调用前重建 CWD（先 `cd /` 再 `cd "$ROOT"`；CWD inode 失效时单次 `cd` 可能不够），并让每个子任务单独落 `.log`，用日志时间戳与字节数判断中断位置而不是依赖终端回显。
- pytest 单进程内同理：`pytest_runtest_setup` 探测 `os.getcwd()`，失败则 `chdir("/")` + `chdir(REPO_ROOT)` 自愈；实测可消掉 docker 覆盖率用例之后的 `getcwd()` 连环失败，且不改断言。
- 判 Docker 引擎可用性必须匹配输出内容（`docker info` 文本含 `Server Version`），不能用退出码；重启引擎用 `powershell Start-Process 'Docker Desktop.exe'` 后轮询该字符串出现。
- 引擎
```

## [Q215] jsonl-line 552  (命中: Canvas)
```text
<system-reminder>
The current system time is Thursday, November 26, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
Canvas 出现以下错误：
Canvas 文件路径：c:\Users\aw\.qoder\projects\c-Users-aw-IdeaProjects-chipdesign-agent\canvases\unified-design-to-eda-acceptance.canvas.tsx

Canvas local image could not be read. Copy it next to the Canvas file and check the path.

请检查这个 Canvas 创建后 Canvas SDK 是否发生了变化。
请根据 canvas skill 中提供的 SDK 文档，将 Canvas 更新为最新 SDK 组件和合法 API 这是怎么回事，你能不能启动服务我到网页端看看
</user_query>
```

## [Q217] jsonl-line 558  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q221] jsonl-line 566  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与
```

## [Q227] jsonl-line 576  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未登记名不会落入后端分支。
10. （第 5 项）工具层补强：FormalReport 增加 rtl/rt
```

## [Q228] jsonl-line 577  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task bac
```

## [Q231] jsonl-line 584  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描">
本条是《Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定》的实现机制补充（约定本身以该条为准，此处不复述分层结论与 fail-closed 策略）：

1. **rebuild_index 机制**：MySQL 表可随时丢弃并从 MinIO 重建。每个版本目录下存有 `meta.json`（`<run_id>/<name>/vNNNN/meta.json`），配合 `MinioArtifactBackend.list_prefix()` + `ArtifactStore.rebuild_index(run_id)` 完成无损恢复；Protocol 中 `list_prefix` 为可选能力，未实现时 rebuild 返回明确 ConfigurationError。

2. **写入路径 put_bytes()**：版本分配(`_allocate_version` 起点取 max(本地最大序号, 索引最大序号)，由 `Path.mkdir()` 原子竞争做跨进程仲裁)→ `_guard_indexed_version` 预检 → 本地内容+meta.json → MinIO 内容+meta.json → `MySQLArtifactIndex.record()` 幂等登记（仅 ER_DUP_ENTRY=1062 回查 checksum，一致视为重放、不一致抛 ArtifactIntegrityError）。写锁粒度为 per-(run_id, name) 分桶。

3. **读取反直觉点**：`versions()` / `manifest()` 直接返回 MySQL 结果、**不回退本地文件系统扫描**。若历史运行未迁移至 MySQL，即使 MinIO 有数据，API 仍返回空列表（前端显示"运行成功但零产物"），必须靠 rebuild 入口恢复——而该入口目前无公开 API/CLI/Make 目标。

4. **范围边界**：用户明确否决了 project_files/snapshots/verification_tasks 跨 run 输入复用表（docs/mysql-schema-draft.md 顶部标注"已否决"），中间产物不建独立检索维度，只靠 run_id 前缀列举。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="前端经 artifacts 端点取产物字节并显式绑定版本">
前端 web/src/api/client.ts 统一通过 /v2/runs/{id}/artifacts/{name}?version=N 获取预览和下载字节，不直连本地路径或 MinIO。服务端读取时校验 checksum，并返回 X-Artifact-Checksum / X-Artifact-Version 响应头。同一逻辑产物名可能对应 visible、hidden 或其他阶段的不同版本，取证与分享须显式绑定版本，不能把 latest 当成可复现引用。存储后端切换（local → minio+mysql）不要求页面改用对象存储地址；今后大文件传输优化应保留服务端鉴权和稳定的版本寻址。
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端改动的执行验证与被禁止执行时的静态核查策略">
## Goal
在 chipdesign-agent 提交代码变更前确定验证方式：默认走执行验证；当阶段禁止运行测试/编译/lint/探测时，用只读手段替代并留痕未验证风险。

## Steps
Step 1: 常规路径 — 依次运行 `npm run typecheck`、`npm test`、`npm run build`，三项全绿方可视为完成
Step 2: 零执行替代 — read_file 回读被适配模块锁定精确签名（构造参数名、返回字段、异常类型、枚举取值），再 grep 每个新引用符号到定义处逐字比对，形成签名对照表
Step 3: 按单向依赖顺序落地 — 契约层 → 适配层 → 编排层 → 前端接线 → 测试定义 → 文档；每层收口确认本层引用符号在上层真实存在且拼写一致
Step 4: 定向静态扫描 — grep 新改文件查未使用导入、同一标识符的第二种调用形态、被删逻辑残留、只在失败时抛异常的判断写法，并用行宽正则替代不可用的 lint；命中处所在函数完整重读再裁决
Step 5: 留痕汇报 — 按批追加"新增/修改文件 + 设计要点 + 已知边界 + 验证未运行"，显式声明零执行并逐条列出待实测风险

## Notes
- 凭记忆写接口签名 causes 适配层大面积参数对不上，动手前必须完整回读被适配模块而非只看摘要
- 底层不提供某能力时放宽判定或写占位空实现 causes 语义污染，必须显式拒绝并用扩展字段保留精确语义
- 汇报不区分"实现完毕"与"验证通过" causes 下游把未跑代码当既有能力复用，必须显式声明零执行
- 未纳入类型检查包含范围的测
```

## [Q234] jsonl-line 593  (命中: Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\Verification_Task_与_Workspace_Canvas_实施计划_feeb287c.md" lines="1-166">
     1→# Verification Task 与 Workspace Canvas 实施计划
     2→
     3→## 目标与边界
     4→
     5→- 在 `Workspace → Design` 下新增 Verification Task：一个 Design 可有多个 Task，Task 可关联多个 Revision、多个验证计划版本和多次 Run。
     6→- Task 是长期业务上下文，不是调度 Job；Run 仍是唯一执行入口。Task 不保存 PASS/FAIL，验证结论只来自现有统一 Run 的已发布证据。
     7→- 验证计划版本是不可变业务配置，只固定受管 Workflow Profile、资源请求、Top 默认值和 clamp 策略；RTL、验证包、约束和参数仍属于 Revision 快照。
     8→- Canvas 负责设计编辑、Task/Plan 编排和结果导航，不在浏览器执行 EDA，不自动把 proposal 写入 Revision，也不自动启动 Run。
     9→- 保留现有直接 Run 能力以兼容旧客户端；Task 关联字段对历史 Run 均为空。本功能不改 v2 API，不引入 Redis 或第二套对象存储。
    10→
    11→## 领域契约
    12→
    13→```text
    14→Workspace
    15→  └─ Design
    16→      ├─ Draft → Revision（不可变执行输入）
    17→      └─ Verification Task（open | archived）
    18→          ├─ Plan v1..vn（不可变，按内容幂等）
    19→          └─ Run 0..n（固定 Revision + Plan + 现有 Workflow/证据链）
    20→```
    21→
    22→### Task
    23→
    24→- 创建：`task_key`、`name`、`description`，可选 `initial_plan`；`task_key` 在 `(scope, design)` 内唯一。
    25→- 修改：名称、描述、`open/archived`，使用 `If-Match` 乐观锁；版本不符返回 409。
    26→- 归档：不删除数据，禁止新 Run；已有 Task、Plan、Run 和证据继续可读。
    27→- Task 列表/详情返回最近 Run 的状态和链接，但不把 Task 状态解释为验证通过。
    28→
    29→### Plan 版本
    30→
    31→- 请求体固定为：
    32→  - `profile`、`profile_version`
    33→  - `resources: ResourceRequest`
    34→  - `top_module: VerilogName | null`
    35→  - `accept_clamp: bool`
    36→  - `message`
    37→- 服务端校验 Profile 属于已登记受管工作流；Run 提交时再次校验当前服务是否启用。
    38→- 同一 Task 内相同规范化 Plan 内容复用已有版本并返回 `created=false`；不同内容追加新版本。
    39→- Plan 只允许追加，不提供 PATCH/DELETE；保存 `body_json`、`checksum`、版本号、创建者和时间。
    40→
    41→### Task 绑定 Run
    42→
    43→- 扩展现有 `POST .../designs/{design_id}/runs`，新增可选 `verification_task_id`、`verification_plan_version_id`。
    44→- `design_revision_id` 仍必填；两个 Task 字段必须同时提供或同时为空。
    45→- Task 必须属于当前 scope 和 Design；Plan 必须属于该 Task；Archived Task 禁止新 Run。
    46→- Task 绑定请求仍携带现有 Profile、资源、Top、clamp 字段；服务端逐项与 Plan 规范化结果比较，不一致返回 409，避免 Run 与所谓计划名不符。
    47→- Run 固化 `verification_task_id`、`verification_plan_version_id`、`verification_plan_version`、`verification_plan_checksum`。
    48→- 幂等指纹加入 Task ID、Plan ID 和 Plan checksum：同键同请求返回原 Run，同键不同上下文返回 409。
    49→
    50→## 数据与迁移
    51→
    52→在 `app/persistence/unified_schema.py` 追加 `unified_11_verification_tasks`，既有迁移 checksum、表列和历史 ID 不变：
    53→
    54→1. 新建 `platform_verification_tasks`
    55→   - `task_id`、`scope_key`、`scope_json`、`design_id`
    56→   - `task_key`、`name`、`description`、`status`
    57→   - `version`、`checksum`、创建/更新者和时间
    58→   - 唯一键 `(scope_key, design_id, task_key)`，列表索引 `(scope_key, design_id, updated_at, task_id)`
    59→2. 新建 `platform_verification_plan_versions`
    60→   - `plan_version_id`、`task_id`、`scope_key`、`design_id`
    61→   - `version`、`body_json`、`checksum`、`message`、创建者和时间
    62→   - 唯一键 `(task_id, version)`、`(task_id, checksum)`，Task 查询索引 `(scope_key, design_id, task_id, version)`
    63→3. `ALTER TABLE platform_unified_runs` 追加四个可空列：
    64→   - `verification_task_id CHAR(32) NULL`
    65→   - `verification_plan_version_id CHAR(32) NULL`
    66→   - `verification_plan_version INT NULL`
    67→   - `verification_plan_checksum CHAR(71) NULL`
    68→   - 增加 `(scope_key, verification_task_id, created_at, run_id)` 索引
    69→4. 不引入级联删除；服务层只做归档。迁移在显式迁移命令中执行，服务启动继续只读校验，不做请求路径 DDL。
    70→
    71→## 后端实现
    72→
    73→### 新增领域模块
    74→
    75→- `app/verification/task_models.py`：Task、Plan、Run 上下文的 Pydantic/DTO 与规范化 checksum。
    76→- `app/verification/task_store.py`：Task CAS、Plan 只追加、Task/Plan/Run 查询，以及 Run 创建事务中的行锁校验。
    77→- `app/verification/task_service.py`：Design 归属、scope 隔离、归档规则、Plan 内容幂等和 Run 上下文解析。
    78→- API Controller 只做参数、授权和响应映射，业务规则不进入 `app/api/v3`。
    79→
    80→### 复用统一 Run 事务
    81→
    82→- `app/workflow/unified/models.py`：`LogicalRun` 增加四个可选 Task/Plan 字段。
    83→- `app/workflow
```

## [Q236] jsonl-line 603  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q239] jsonl-line 613  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端React+Vite+TS技术栈与依赖演进">
项目前端（web/）采用 React 18 + Vite + TypeScript，无组件库（不使用 MUI/AntD 等），样式为手写 CSS（styles.css）。运行依赖：react、react-dom、react-router-dom、monaco-editor / @monaco-editor/react（代码与 Diff 视图）、@xterm/xterm（日志终端）。新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。

重要更正：@xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走**自研 Canvas 2D**方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。注意：依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警。
</memory>
<memory id="907d4338-1c9d-484a-8ed2-664673c2f48d" title="界面区块为空时端点到渲染可达性的四层定界流程">
前端页面"某个列表/区块为空"时，禁止直接归因于持久化或后端能力缺失，必须按以下四层各自取证后再下结论：

1. **端点存在性**：对运行中的服务直接请求该页面所调用的接口。返回 404 表示**当前进程没有这条路由**——最常见成因是代码已新增端点但服务未重启加载，属部署态问题，与数据、存储后端均无关。此时应改代码之外的动作（重启服务）而非查数据库。
2. **数据落盘性**：同时请求同资源的既有细粒度接口（如单 run 的产物列表）。若返回 200 且有内容，即证明数据已持久化，可直接排除"没存进去"。
3. **配置生效性**：读 /v2/health 回显的 storage 等模式字段确认实际启用了哪条后端。此项与第 1 项是**互相独立的两件事**，不得合并成"因为没启用 MySQL/MinIO 所以列表空"。
4. **前端渲染可达性**：定位前端消费该数据的组件及其类型/预览白名单（如 waveform 只在 trace_format=vcd 时产出 artifact）。页面不显示可能只是没有对应渲染分支而非没有数据，跳过此步会把功能边界误判成缺陷。

配套纪律：有副作用的命令（kill/写系统路径）在 IDE 沙箱内报 `Wsl/Service/CreateInstance/E_ACCESSDENIED` 而同形态只读命令成功时，按权限不足申请跳出沙箱重跑同一条命令，核实结果一律另起无管道只读查询（成因与判据见「沙箱令牌拒绝WSL写操作且sudo无NOPASSWD」）。该判定已写入 README.md 故障排查表。

验证闭环：上述四层定界完成后，用满足开启条件的最小请求体实际跑通一次以反证假设，并对下载到的产物做完整性比对（服务端声明摘要 vs 本地计算摘要），证明链路每一环都真而非拿到一个同名文件。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q240] jsonl-line 618  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 测试环境需手动 Mock Canvas 与 ResizeObserver">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q242] jsonl-line 623  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q243] jsonl-line 625  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q245] jsonl-line 636  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q246] jsonl-line 640  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q247] jsonl-line 642  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q248] jsonl-line 645  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q251] jsonl-line 657  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q252] jsonl-line 658  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q253] jsonl-line 660  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 w
```

## [Q254] jsonl-line 665  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q256] jsonl-line 671  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="63ae5cfc-e829-45bb-a96c-d04b9330c809" title="停掉疑似卡死pytest并诊断产物检索页空白成因">
## Task description
- Core requirement: 用户依次要求 (1) "先停掉"疑似卡死的全量 pytest；(2) 把沙箱内 wsl kill 报 E_ACCESSDENIED 的判定写进开发文档；(3) 确认前端六项适配是否可用；(4) 回答"网页里 runs 有内容而 artifacts 没有，是持久化没适配还是数据没存进去"。
- Task background: 上一轮交付了 GET /v2/artifacts 跨 run 检索与前端 ArtifactsPage，只做过 typecheck/test/build，从未真实浏览器联调；全量 pytest 在 WSL 侧长时间无输出，PROGRESS.md 已写下"未取得结论、卡在 9p"的判断。

## Execution process
1. 终止进程：首条 `wsl -e bash -lc 'kill -TERM ...'` 在沙箱内返回 Wsl/Service/CreateInstance/E_ACCESSDENIED；同形态只读 ps 命令此前成功，据此判定为沙箱受限令牌而非 WSL 故障，按 required_permissions=all 重跑同一条命令后终止成功。
2. 核实结果用无管道形式 `pgrep -a -f "pytest"`，输出只剩命令自身 bash（自匹配假象），确认 PID 4403/4397/5004/5003 已全部退出、无残留。
3. 推翻原判断：终端此时吐出完整汇总 `3 failed, 1069 passed, 6 deselected, 7 errors in 1286.26s (0:21:26)`——pytest 并非死锁而是 /mnt/c 上 9p 慢 I/O；SIGTERM 前汇总已生成，故计数可信。
4. 失败归因：7 ERROR 来自 tests/integration/test_docker_isolation.py 的 module 级 plan fixture 按设计抛 InfrastructureFault（镜像缺失/daemon 不可达）；3 FAILED 为 test_coverage_real.py 与 test_fifo_simulation.py 因 EDA_DOCKER_IMAGE 未配置走 fail-closed；README 故障排查已登记该现象为预期行为而非回归。另发现退出码显示 0 是被 `| tail 
```

## [Q257] jsonl-line 672  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://lo
```

## [Q259] jsonl-line 679  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q263] jsonl-line 708  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q270] jsonl-line 725  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 测试环境需手动 Mock Canvas 与 ResizeObserver">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q274] jsonl-line 735  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q282] jsonl-line 745  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="aa97a71d-700c-4fb4-a0c7-163170ce47ab" title="RTL Harness 全仓可重定位性审计与命名路径收口">
## Task description
- Core requirement: 对 chipdesign-agent（RTL Agent Harness）执行 E1.5 全仓 Relocatability Audit，排查未暴露的绝对路径、artifact 命名、spec↔RTL 接口契约适配问题；只允许只读扫描 + 新增测试 + 非保护性修复（先出 diff），禁止 live LLM 调用、改 prompt/阈值/隐藏测试/样本、动 Docker。
- Task background: E1 基线已发现 INTERFACE_CHANGED 95 次、artifact 名超 128、暂存 Makefile bind-mount 路径漂移等缺陷；需判断是否还有同类未踩到的问题，并为 247×3 全量实验前给出风险分级。

## Execution process
1. 绝对路径扫描（out/e15/a02_abspath.py）：初版用 rglob 遍历过大目录被取消，改为 os.walk 剪枝并把扫描面拆成"源码面 651 文件 / 证据生成物 24 文件"两层，命中按 A/B/C/D 分类，结果 228 条源码面命中（A=117、C=92、D=19）。
2. 逐条人工复核 D 类：docker/Dockerfile 与 bench/mutants/docker_sample.py 的 /opt/eda 属容器内固定布局归为 A；tests/integration/test_docker_isolation.py 与 docker_checks/*.sh 写死宿主 /home/aw、/mnt/c/Users/aw 判定 HIGH，但两文件在受保护清单内只能报告。
3. Artifact 命名入口清点：共 16 个生成点（app/graph/nodes.py 7 处 f"{spec.design}_*"、cocotb_runner 3 处 artifact_name、debug_policy 2 处、coverage.py 2 处、workers.py 1 处写死 fifo、run_workflow 1 处 design_label）。
4. 契约三向核对（a04_contract.py / a04b_contract_samples.py）：复用生产代码 load_spec_yaml + extract_interface + contract_from_spec，26 个 examples/<design> 全部 CONTRACT-OK；250 份样本 RTL 中 248 OK，差异 2 处——负例 fifo_iface.sv（预期）与 cirfix_mux_4_1_kgoliya_buggy1（真缺陷）。
5. 缺陷定性：mux 样本 truth.json 标 defect_class="port_width"，唯一合法修复须把 output reg out 改成 [3:0]，必被 check_interface_unchanged 判 INTERFACE_CHANGED → 结构性不可修；量化边界 cirfix 1/20、mutants 0/201。
6. 修复 F1：examples/common.mk 新增 REPO_ROOT ?= $(abspath $(ROOT)/../..) 并把 PYTHONPATH、verify 的 check_results.py、coverage-verify 三处层级推导改用 $(REPO_ROOT)，使暂存工程（staged Makefile 已显式定义 REPO_ROOT，?= 不覆盖）也能正确解析仓库根。
7. 修复 F2：cocotb_runner.artifact_name 新增 _sanitize_name 净化非法字符；首轮测试暴露"全非法字符退化成同一个 x 丢唯一性"，补 hash 后缀修正。
8. 修复 F3/F4：design_label 从 scripts/run_workflow.py 下沉到 app/agent/spec_source.py 作单一来源，并把 except (OSError, ValueError) 扩到 ChipDesignError（原写法捕不到 load_spec_yaml 实际抛出的 SpecValidationError，回退分支是死代码）；app/api/workers.py 的 design="fifo" 改为 design_label(example_path, spec_path)。
9. 新增 tests/unit/test_relocatability.py 共 16 条测试：真跑 make 验证两层仓库根解析、7 组非法字符净化、超长+全非法唯一性、坏 spec 回退、worker 命名随 spec、mux 补丁真实被接口闸门拒绝；make 探测需 PATH 未命中时回退 ~/.local/eda/bin/make。
10. 全量 pytest：4 failed, 662 passed, 7 skipped, 3 deselected in 446s，较 E1 基线 +16 passed 且失败集合不变（4 failed 全为 Docker 镜像缺失的环境失败）。
11. 受保护文件审计（a06_protected_diff.py）：47 项中 45 未变，debug_policy.py 与 patches.py 与 p8 快照不一致，经 out/e1/e_evidence_seg3/5.md 与 PROGRESS.md 追溯确认是 E1 的 C-12 改动遗留、非本轮引入。
12. 报告落 out/e15/E15_REPORT.md 并按十项口径汇报，给出 BLOCKER/HIGH/MEDIUM/LOW 分级，停止等待授权。

## Related files
- /out/e15/a02_abspath.py
- /out/e15/a04_contract.py
- /out/e15/a04b_contract_samples.py
- /out/e15/a06_protected_diff.py
- /out/e15/E15_REPORT.md
- /examples/common.mk
- /app/tools/eda/cocotb_runner.py
- /app/agent/spec_source.py
- /app/api/workers.py
- /tests/unit/test_relocatability.py

## Notes
- Windows 侧 python 是 Microsoft Store 占位符不可用，所有脚本必须经 wsl -d Ubuntu + ~/.venvs/cda/bin/python 执行；PowerShell 会把多行引号命令吞进续行缓冲导致会话卡住，需先发一个闭合引号恢复，之后一律走 .py + py.sh 包装器，禁止内联多行 python。
- 审计脚本第一版把生成物（examples/*/out/coverage/**、sim_build、bench/mutants/report.json）与源码混在一起统计，命中数失真；分两层后结论才可解释。
- SearchReplace 写入中文注释出现过乱码字符（"l省"），编辑后需复查非 ASCII 内容。
- 仓库无 git commit，git diff 为空，修改文件清单与受保护审计只能靠自写 sha256 比对脚本与 mtime 佐证。
- 发现另有并发会话在同一时刻写 out/e1/e_evidence_seg{4,5}.md 与 PROGRESS.md，为避免覆盖选择不改 PROGRESS.md。
- 尚未解决：API 非 fifo 设计因 deps.testbench_relpath/golden_rtl_relpath 固定 fifo 路径必然在 verify.prepare 失败，需 RunRequest 增可选字段（对外接口变更，仅提案）；产物目录不含 run_id 导致并发
```

## [Q285] jsonl-line 752  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q286] jsonl-line 765  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指向同一份底层分层集合，磁盘上并不存在多份拷贝；排查镜像"重复"时必须先看 IMAGE_ID 是否相同，只有 IMAGE_ID 不同才可能是真实额外占用。当前唯一在用镜像为 6.9（`backend/.env.local` 的 EDA_DOCKER_IMAGE），6.6/6.8 仅作历史留档。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 c
```

## [Q312] jsonl-line 842  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q314] jsonl-line 849  (命中: Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\v2-retirement_feeb287c.md" lines="1-202">
     1→# 旧 v2 工作流退役实施方案
     2→
     3→## 摘要
     4→
     5→- `app/api/v2` 不是纯旧 Runner：`unified.py` 是企业 v3 的受限兼容路由，`service.py` 同时包含旧 `V2RunManager` 和历史读取 `ArchivedV2Read`。
     6→- `app/workflow/v2` 不是纯旧执行链：`contracts.py`、`registry.py`、`dependencies.py` 和 `schemas.py` 仍被 v3、EDA、Canvas、回归、调度和测试直接使用。
     7→- 推荐顺序：**迁移共享模型与历史读取 → 下线旧控制台和独立旧 API → 迁移 v3 原生历史端点并收缩 `/v2` → 经单独批准后删除旧执行链**。
     8→- 全程不删除或重写历史 Run、报告、Artifact、ZIP、数据库卷和 `results.xml`；不修改测试或 Reference Model 掩盖兼容问题。
     9→- 当前 `app/api/v2/unified.py` 为未跟踪文件，任何迁移或删除前必须单独保存快照并确认归属。
    10→
    11→## 审计基线与模块边界
    12→
    13→### 可退役的旧执行链
    14→
    15→- `app/api/v2/app.py`：旧独立 HTTP 执行服务。
    16→- `app/api/v2/runner.py`：旧 Runner。
    17→- `app/workflow/v2/{cli,context,eda,graph,nodes,routing,sandbox,services,simulation,state,subgraphs,regression}.py`：旧图、节点、服务、沙箱和回归执行。
    18→- `app/workflow/v2/export.py`：旧执行导出；历史 ZIP 读取所需的常量和校验 helper 必须先抽出。
    19→- `scratch/tools/workflow_v2.py`：旧 CLI 薄入口，最后清理。
    20→
    21→### 历史兼容必须保留或迁移
    22→
    23→- `app/api/v2/schemas.py`：兼容请求和读视图。
    24→- `app/api/v2/service.py::ArchivedV2Read`、`ArchivedV2Evidence`、`archive_provenance`、`unified_report_view`。
    25→- `app/api/v2/unified.py::register_unified_v2_routes`。
    26→- `app/persistence/run_store.py::ArchivedV2RunStore` 及历史 scope 映射。
    27→
    28→### 共享中立模型必须先迁出旧目录
    29→
    30→- `app/workflow/v2/contracts.py`：`DesignId`、摘要、文件路径等契约。
    31→- `app/workflow/v2/registry.py`：设计 profile、test suite、expected test count。
    32→- `app/workflow/v2/dependencies.py::DependencyManifest`。
    33→- `app/workflow/v2/schemas.py`：`WorkflowReportV2`、`StageResultV2` 及历史报告实际引用的 options/evidence 类型。
    34→
    35→### 其他
    36→
    37→- `app/api/v2/store.py` 仅为 `V2RunStore = MySqlRunStore` 兼容别名；仓库内未发现生产导入方，外部消费者盘点后再处置。
    38→- `scripts/serve_api.py` 实际启动 v1 `app.api.app:create_app`，不属于本次 v2 删除范围。
    39→
    40→## 阶段 0：冻结基线与外部影响面
    41→
    42→1. 生成只读基线文件 `scratch/v2-retirement-baseline.json`，记录：
    43→   - v2/v3 端点清单；
    44→   - 前端旧路由清单；
    45→   - Compose 服务拓扑；
    46→   - 代表性历史 Run 的报告、Artifact、ZIP 字节数、SHA-256、version 和显式 scope；
    47→   - 当前导入关系和未跟踪文件清单。
    48→2. 从本地 CI、部署配置、反代日志和 API 文档盘点 `/v2` 外部消费者；无法确认的消费者按“仍在使用”处理。
    49→3. 验证 v3 历史兼容所需的 ledger、统一 scratch image、数据库和 Artifact 存储配置；缺失时停止后续切换。
    50→4. 固定旧路由迁移行为：
    51→   - `/` → `/workspaces`；
    52→   - `/runs`、`/runs/new`、`/designs` → 工作区选择页；
    53→   - `/runs/:runId` 仅通过显式历史 scope 映射跳转，映射缺失或不唯一时显示受控迁移页；
    54→   - `/artifacts` → 工作区/Run 作用域 Artifact 浏览器；
    55→   - `/canvas/legacy` → `/workspaces`；
    56→   - `/canvas/local` 先迁移草稿与 advice，未迁移前不得直接下线；
    57→   - `/login`、`/workspaces/*`、`/enterprise`、`/canvas` 保留。
    58→
    59→**验收：** 基线文件完整，外部消费者清单和旧路由映射无未知项。
    60→
    61→**回滚：** 本阶段不改代码，无需回滚。
    62→
    63→## 阶段 1：迁移共享模型和历史读取
    64→
    65→### 新增模块
    66→
    67→- `app/models/workflow_contracts.py`
    68→- `app/models/workflow_dependencies.py`
    69→- `app/models/workflow_report_v2.py`
    70→- `app/verification/registry.py`
    71→- `app/security/archive_visibility.py`
    72→- `app/api/v3/legacy_history.py`
    73→- `app/api/v3/compat_v2.py`
    74→- `app/api/v3/compat_v2_schemas.py`
    75→- `scripts/read_v2_history.py`
    76→
    77→### 实施内容
    78→
    79→1. 迁出 `contracts.py`、`registry.py`、`DependencyManifest` 和历史报告模型，保持类名、字段 alias、默认值、校验器和 JSON schema 合同。
    80→2. 从 `service.py` 抽出历史读取闭环，确保 `legacy_history.py` 不再导入旧 graph、export、regression、simulation 或 Runner。
    81→3. 从 `export.py` 抽出历史 ZIP 读取所需的 `MAX_EXPORT_TOTAL_BYTES`、`hidden_member_reason` 等 helper。
    82→4. 将 `unified.py` 和兼容 schemas 迁入 v3 兼容层，保持 `/v2/*` 端点合同。
    83→5. 更新 v3、EDA、Canvas、回归、调度和前端共享类型的导入。
    84→6. 旧路径保留 re-export shim；`V2RunManager` 暂不删除。
    85→7. 新历史 CLI 只提供 report/artifact/export 只读能力，不提供 run/ladder/serve。
    86→
    87→### 验收测试
    88→
    89→- `tests/unit/test_unified_history.py`
  
```

## [Q315] jsonl-line 850  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="6c2fdb42-65bd-4ee6-95c8-465c700a2bd8" title="v2 前端启动展示与 Docker 隔离波形产出验证闭环">
## Task description
- Core requirement: 打开前端查看效果；回答"持久化 Phase 7 是否未实现导致前端无法正确展示"与"为什么看不到波形图"；按用户引用的路径实际打通"配好 EDA_ISOLATION → 提交 trace_format=vcd 的运行 → 下载 waveform"。
- Task background: web/ 前端（React+Vite）此前只做过 typecheck/单测/build，从未对真实后端做端到端验收；v2 API 以 `make v2-serve` 裸启动时 `isolation.effective=none`，POST /v2/runs 会 fail-closed 返回 503；服务端 trace_format 默认 none 不产波形。

## Execution process
1. 起前端：PowerShell 侧 `cd web; node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" run dev` → VITE v8.3.8 ready in 203 ms，http://localhost:5173（探测 8000 端口确认后端未起，如实告知看到的是 TokenGate 之外的"Cannot reach the API"设计行为而非前端故障）。
2. Phase 7 判定（只读证据链）：PROGRESS.md 第 1724-1726 行原文为"（未开始；MySQL / MinIO / 商业 EDA（P2）。只做接口与未配置状态，不得伪造可用。）"；app/ 全仓 grep `MYSQL_DSN|MINIO_ENDPOINT|minio|mysql` → 0 命中，即 .env.example 里那 4 个变量设了也被静默忽略（是"没实现"而非"连不上"）。
3. 澄清 v2 持久化其实已实现且不走 Phase 7：状态层 `app/api/v2/store.py` 的 V2RunStore（SQLite，user_version=1，默认 runs/v2/api.sqlite3）+ 产物层 `app/storage/artifact_store.py` 的 ArtifactStore（本地 FS，布局 artifacts/<run_id>/<name>/v0001/<filename>，带 version+checksum）；`ArtifactRef.uri` 只是逻辑标识 `artifact://...`（app/models/artifacts.py:82-89），浏览器打不开，web/src 里 uri 仅出现在类型定义与测试 fixture，取文件一律走 `/v2/runs/{id}/artifacts/{name}?version=N` + Bearer → 结论：后端换 MinIO 或留在本地 FS 对前端零影响，前端展示不受 Phase 7 阻塞。
4. 波形三层定界（全部落到文件行号）：① 当时 runs.total=0 无任何记录，且 effective=none 使提交必 503；② app/workflow/v2/schemas.py:64 trace_format 默认 "none"、:147-150 waveform 为 `ArtifactRef | None`，app/tools/eda/cocotb_runner.py:350-362 只有 waves=True 才收集 dump.vcd 并写 ArtifactKind.WAVEFORM，app/workflow/v2/simulation.py:114-121 对 fst 显式抛 UnsupportedToolError（不做静默降级）；③ web/src/components/SimulationCard.tsx 只在波形存在时渲染一个 DownloadButton，ArtifactTable.tsx 文本预览白名单 sv/v/vh/txt/log/json/yaml/yml/xml/sdc/sby/csv 不含 v
```

## [Q316] jsonl-line 852  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_plan_created
content: Recall triggered by a newly created task plan; ignore if the current plan is unrelated to past experience

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_ST
```

## [Q318] jsonl-line 857  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell经wsl转发命令的引号插值与管道剥离陷阱">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 的引号/插值/管道陷阱（分两层）：

**A. 管道符与特殊字符被剥离（探测假阴性主因）**
单引号内的 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 替换成空串；③ 带反引号的 Select-String 一行命令让终端进入 `>>` 续行（出现 `>>` 时发送 `echo reset` 退出）。
处置：跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件再 `bash <脚本绝对路径>`，脚本内可自由用管道与循环，只回显行数或尾部几行；不要依据一条含管道/`$()`/反引号的 `wsl bash -lc` 命令的空输出断定目标进程不存在或命令失败。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志。`pgrep -f` / `pkill -f` 会匹配自身命令行，核实进程用落盘 ps 输出。

**B. 变量插值、内层引号与 PATH 空格**
1) 外层双引号时 PowerShell 先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`；纯命令场景改用单引号外层。
2) 查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（后者被先插值成空串，会误判"WSL 无图形会话"；本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 需内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 使内层引号失真；实测「外层双引号 + 内层单引号」且代码中不出现 `$` 可正常执行；超 500 字符或多行逻辑落成 `scratch/tools/*.py|sh` 再执行。
4) 若脚本里 `export PATH="$HOME/.local/bin:$PATH"` 而继承 PATH 含 `Program Files`、`(x86)`、空格，bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。

适用于 Windows PowerShell + WSL2 的任何远程 shell 探测；不适用于原生 Linux bash 会话。（来源：Bash）
</memory>
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact 存储实现细节：rebuild_index、幂等登记与索引不回退扫描">
本条是《Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定》的实现机制补充（分层结论与 fail-closed 策略以该条为准，此处不复述）：

1. **rebuild_index 机制**：MySQL 表可随时丢弃并从 MinIO 重建。每个版本目录下存有 `meta.json`（`<run_id>/<name>/vNNNN/meta.json`），配合 `MinioArtifactBackend.list_prefix()` + `ArtifactStore.rebuild_index(run_id)` 完成无损恢复；Protocol 中 `list_prefix` 为可选能力，未实现时 rebuild 返回明确 ConfigurationError。

2. **写入路径 put_bytes()**：版本分配(`_allocate_version` 起点取 max(本地最大序号, 索引最大序号)，由 `Path.mkdir()` 原子竞争做跨进程仲裁)→ `_guard_indexed_version` 预检 → 本地内容+meta.json → MinIO 内容+meta.json → `MySQLArtifactIndex.record()` 幂等登记（仅 ER_DUP_ENTRY=1062 回查 checksum，一致视为重放、不一致抛 ArtifactIntegrityError）。写锁粒度为 per-(run_id, name) 分桶。

3. **读取反直觉点**：`versions()` / `manifest()` 直接返回 MySQL 结果、**不回退本地文件系统扫描**。若历史运
```

## [Q320] jsonl-line 861  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="9c071def-d044-4a66-b5c4-ddd29ffc593a" title="MySQL+MinIO 持久化下 Artifact 存储层可靠性改造">
## Task description
- Core requirement: 用户确认坚持 MySQL + MinIO 持久化方案后，要求先规划该模式下的架构、再执行改进现有问题，且明确"先不要测试"；最后追问"前端适配了吗"。
- Task background: `app/storage/artifact_store.py` 的 `put_bytes()` 在单把全局 `threading.Lock` 内依次做 本地写 → MinIO put → MySQL `record()`；`record()` 用裸 INSERT，撞 `PRIMARY KEY (run_id,name,version)` 即抛 `ArtifactIntegrityError` 使整个 run 失败；`meta.json` 只落本地导致索引无法从 MinIO 重建。同时用户确立产品原则"端到端，中间产物不重要，只要最终交付结果"，直接否决了此前草案中的 11 张项目/快照表。

## Execution process
1. 架构判据定调：MinIO = 字节权威副本，MySQL = 可重建的物化视图，本地目录 = 可删缓存；判据一句话"索引必须能只凭 MinIO 重建"。
2. `app/persistence/artifact_index.py`：新增 `DUPLICATE_ENTRY = 1062`；`record()` 改为只对重复键错误回查已有行比对 checksum（一致视为幂等重放返回，不一致才抛 `ArtifactIntegrityError`），其它 `IntegrityError` 仍映射 `StorageBackendError`；不依赖 `cursor.rowcount`（`CLIENT_FOUND_ROWS` 会失真）；模块文档由"只增不删"改为"幂等登记 + 物化视图"。
3. `app/storage/artifact_store.py`：① 全局锁改 per-`(run_id, name)` 分桶（`_locks` + `_locks_guard`）；② 新增 `_guard_indexed_version()` 写入前索引预检（用 `getattr` 探测可选 `get`，缺失不崩）；③ `_write_meta` 后把 `meta.json` 一并 put 到 `<run>/<name>/vNNNN/meta.json`；④ 新增 `rebuild_index(run_id)`（`list_prefix` → 逐个读 meta → 幂等登记）；⑤ `_allocate_version()` 起点改为 `max(本地最大序号, 索引最大序号)`，`duplicate_of` 判定同步扩展到索引。
4. `app/storage/minio_backend.py`：新增 `list_prefix(prefix) -> list[tuple[str,int]]`（原只有 put/get/exists/probe）。
5. `app/storage/backend.py`：Protocol 声明 `list_prefix` 为可选能力，未实现的后端由 `rebuild_index` 返回明确 `ConfigurationError` 而非 `AttributeError`；全仓 grep 确认无 `isinstance(..., ArtifactRemoteBackend)`，扩展安全。
6. 测试桩同步（只改代码不运行）：`tests/unit/test_storage_remote.py` 加 `FakeBackend.list_prefix`、`FakeIndex.get`、`record` 改幂等、`backend.puts == 1` 改为 `== 2`（内容 + meta）；`tests/integration/test_storage_docker.py` 断言改为"同内容幂等、异内容被拒"。
7. 文档收口：`docs/mysql-schema-draft.md` 顶部标注**已否决**（端到端路线无输入复用场景），修正 §1 两处失实描述并新增 §8 记录实际落地；`PROGRESS.md` 追加章节（架构定位 / 为什么改 / 改动表 / 语义变更 / 未做 / 边界）。
8. 前端适配核查（纯读代码）：本次只动服务端存储内部，`/v2/*` 契约、字段与 `X-Artifact-Version/Checksum` 头零变化；前端 `version` 三处用法（ArtifactTable 的 `name@version` key、RtlViewer 的 `v{version}` 文案、client.ts 的 `?version=` 精确回取）都不假设连续性；`duplicate_of` 仅在 `web/src/api/types.ts` 声明、无组件消费 → 前端不需要改代码。
9. 发现并上报真缺口：`versions()/manifest()` 在索引存在时直接返回 MySQL 结果、不回退本地扫描，故 MySQL 表丢失时 `/v2/runs/{id}/artifacts` 返回空、`artifact_count` 变 0，而 `rebuild_index()` 目前没有任何 API/CLI/Make 入口。

## Related files
- /app/st
```

## [Q321] jsonl-line 863  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="443d3d26-7f27-499a-aa6b-afd8780f1925" title="Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定">
用户要求 Artifact 元信息落 MySQL，文件字节（含 VCD 波形）落 MinIO，不把大文件作为数据库 BLOB。当前源码已实现 app/persistence/artifact_index.py 的 MySQLArtifactIndex、app/storage/minio_backend.py 的 MinioArtifactBackend，以及 app/storage/factory.py 的配置装配；CDA_STORAGE_BACKEND 支持 local 与 minio+mysql。远程模式中 MinIO 保存权威字节，MySQL 保存版本、checksum、类型、大小和对象键，本地目录作为工作缓存。远程配置缺失或不可连接时 fail-closed，不静默退回本地。此接线仅表示 Artifact 分层已实现；app/api/v2/store.py 的运行状态仍使用 SQLite，不代表用户、项目或运行记录已迁移到 MySQL。本次核对为源码阅读，不代表当时服务在线状态。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q324] jsonl-line 871  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q326] jsonl-line 876  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q332] jsonl-line 898  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；h
```

## [Q334] jsonl-line 905  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；h
```

## [Q340] jsonl-line 929  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q341] jsonl-line 938  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 make v2-serve PYTHON=~/.venvs/cda/bin/python`（WSL 下从 /mnt/c/... 仓库根执行；make 位于 ~/.local/eda/bin/make）。关键点：

① 隔离模式由进程启动时的环境变量固定，无法从外部注入，改配置只能重启进程；API 提交恒按不可信输入处理，未设 `EDA_ISOLATION=docker` 时 health 显示 `isolation.effective=none`，此时 `POST /v2/runs` fail-closed 返回 503，而 Dashboard/Runs 只读页面仍正常。
② Docker 镜像必须用 `cda-eda:6.9`，`cda-eda:6.8` 缺 pydantic 会在 docker 仿真时报 ModuleNotFoundError。
③ CORS 生效验证：带 Origin 发 OPTIONS 预检应返回 200 且含 access-control-allow-origin/methods，实际 GET 响应还应 expose X-Artifact-Checksum/X-Artifact-Version/X-Export-Package。注意 CORS 变量必须作为**进程环境变量**传入，写进仓库根 .env 不会被读取（成因见「LLM 环境变量、凭据目录与多来源切换」）。
④ 请求体 `options.trace_format` 默认 `none`（不产波形），须显式传 `"trace_format":"vcd"` 才生成 dump.vcd；传 `fst` 触发 UnsupportedToolError 使该次运行失败。
⑤【阶段四修正】运行状态库已从 SQLite(runs/v2/api.sqlite3) 迁移到 MySQL platform_runs，CHIPDESIGN_V2_STATE_DB 不再被读取，重启不再对旧 SQLite 做 INTERRUPTED 标记；MySQL 侧的遗留活动记录恢复语义以新代码为准，引用本条时勿再假定存在 SQLite 状态副作用。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,r
```

## [Q348] jsonl-line 961  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="4ab8cef8-88a6-4131-8d69-c93fb986c8d2" title="WSL2+Docker Desktop 容器取证与批量任务的三类静默失败">
Bug class: Windows + WSL2 + Docker Desktop 环境下容器取证与批量长任务的三类静默失败

Root cause:
1. `wsl.exe bash -lc '…'` 外层单引号会被 PowerShell 重新拼装成 `bash -lc "…"`，导致内层任何引号形态都失真：`sh -c "command -v a b"` 在 dash 下只接受单个参数而整体返回非零；`echo /*` 被 WSL 侧 glob 抢先展开成宿主路径；`python3 -c "…(...)"` 的括号触发 `syntax error near unexpected token '('`。表现为"命令看起来没输出"，极易被误读成容器目录为空（实测曾据此误判 `/` 是空目录）。
2. drvfs（/mnt/c）在密集文件 I/O 之后会出现 `getcwd()` 失败，子进程 Python 在 import 阶段抛 `KeyError: 'scripts'` / `FileNotFoundError: [Errno 2]`，而仓库目录实际完好——脚本只在开头 `cd` 一次时，后续每次调用都会踩到。已确认触发源可为 Docker Desktop 对 `/mnt/c` 的 bind mount + 密集 I/O；失效可跨进程（父 bash 的 CWD 也失效，新 Python 解释器启动即 `Fatal Python error: error evaluating path`），目录本身仍可访问，`chdir` 绝对路径能成功。
3. Docker Desktop 引擎停止后，WSL 内 docker CLI 打印 "The command 'docker' could not be found in this WSL 2 distro."，且该调用**退出码为 0**；用 `if docker info >/dev/null; then` 判活会得出"引擎已就绪"的错误结论，真正原因只是 daemon 未运行。

Fix pattern:
- 容器取证一律避开内层 shell：用 `docker run --rm --entrypoint <可执行文件> <image> <args…>` 直接传数组（`ls -la /`、`which a b c`、`python3 -m pip --version`），需要复杂逻辑时把命令落成 `scratch/tools/*.sh|*.py` 再 `wsl.exe bash <绝对路径>` 执行。
- 批量驱动脚本必须在**每次**子任务调用前重建 CWD（先 `cd /` 再 `cd "$ROOT"`；CWD inode 失效时单次 `cd` 可能不够），并让每个子任务单独落 `.log`，用日志时间戳与字节数判断中断位置而不是依赖终端回显。
- pytest 单进程内同理：`pytest_runtest_setup` 探测 `os.getcwd()`，失败则 `chdir("/")` + `chdir(REPO_ROOT)` 自愈；实测可消掉 docker 覆盖率用例之后的 `getcwd()` 连环失败，且不改断言。
- 判 Docker 引擎可用性必须匹配输出内容（`docker info` 文本含 `Server Version`），不能用退出码；重启引擎用 `powershell Start-Process 'Docker Desktop.exe'` 后轮询该字符串出现。
- 引擎不可用期间跑隔离模式会得到 ISOLATION_UNAVAILABLE（fail-closed，不降级为宿主执行），这批记录不产生 artifacts，必须当作基础设施中断重跑，不得计入用例结论。

Reusable lesson: Don't infer container filesystem state or engine health from a quoted one-liner's empty output / zero exit code because the quoting layer and the CLI shim both fail silently; instead pass argv arrays via --entrypoint (or a script file) and gate on stdout content. Applies to any WSL2-backed Docker Desktop automation and to batch jobs whose cwd lives on /mnt/*; does not apply to native-Linux ext4 runs with a local docker socket, nor to single short read-only commands that contain no quotes or globs.
</memory>
<memory id="63ae5cfc-e829-45bb-a96c-d04b9330c809" title="停掉疑似卡死pytest并诊断产物检索页空白成因">
## Task description
- Core requirement: 用户依次要求 (1) "先停掉"疑似卡死的全量 pytest；(2) 把沙箱内 wsl kill 报 E_ACCESSDENIED 的判定写进开发文档；(3) 确认前端六项适配是否可用；(4) 回答"网页里 runs 有内容而 artifacts 没有，是持久化没适配还是数据没存进去"。
- Task background: 上一轮交付了 GET /v2/artifacts 跨 run 检索与前端 ArtifactsPage，只做过 typecheck/test/build，从未真实浏览器联调；全量 pytest 在 WSL 侧长时间无输出，PROGRESS.md 已写下"未取得结论、卡在 9p"的判断。

## Execution process
1. 终止进程：首条 `wsl -e bash -lc 'kill -TERM ...'` 在沙箱内返回 Wsl/Service/CreateInstance/E_ACCESSDENIED；同形态只读 ps 命令此前成功，据此判定为沙箱受限令牌而非 WSL 故障，按 required_permissions=all 重跑同一条命令后终止成功。
2. 核实结果用无管道形式 `pgrep -a -f "pytest"`，输出只剩命令自身 bash（自匹配假象），确认 PID 4403/4397/5004/5003 已全部退出、无残留。
3. 推翻原判断：终端此时吐出完整汇总 `3 failed, 1069 passed, 6 deselected, 7 errors in 1286.26s (0:21:26)`——pytest 并非死锁而是 /mnt/c 上 9p 慢 I/O；SIGTERM 前汇总已生成，故计数可信。
4. 失败归因：7 ERROR 来自 tests/integration/test_docker_isolation.py 的 module 级 plan fixture 按设计抛 InfrastructureFault（镜像缺失/daemon 不可达）；3 FAILED 为 test_coverage_real.py 与 test_fifo_simulation.py 因 EDA_DOCKER_IMAGE 未配置走 fail-closed；README 故障排查已登记该现象为预期行为而非回归。另发现退出码显示 0 是被 `| tail -30` 掩盖，conftest 本应收口为 69。
5. PROGRESS.md 修正：删去"未取得结论/卡在环境层"表述，改为记录真实汇总，并把 wchan=p9_cli
```

## [Q356] jsonl-line 994  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="9c071def-d044-4a66-b5c4-ddd29ffc593a" title="MySQL+MinIO 持久化下 Artifact 存储层可靠性改造">
## Task description
- Core requirement: 用户确认坚持 MySQL + MinIO 持久化方案后，要求先规划该模式下的架构、再执行改进现有问题，且明确"先不要测试"；最后追问"前端适配了吗"。
- Task background: `app/storage/artifact_store.py` 的 `put_bytes()` 在单把全局 `threading.Lock` 内依次做 本地写 → MinIO put → MySQL `record()`；`record()` 用裸 INSERT，撞 `PRIMARY KEY (run_id,name,version)` 即抛 `ArtifactIntegrityError` 使整个 run 失败；`meta.json` 只落本地导致索引无法从 MinIO 重建。同时用户确立产品原则"端到端，中间产物不重要，只要最终交付结果"，直接否决了此前草案中的 11 张项目/快照表。

## Execution process
1. 架构判据定调：MinIO = 字节权威副本，MySQL = 可重建的物化视图，本地目录 = 可删缓存；判据一句话"索引必须能只凭 MinIO 重建"。
2. `app/persistence/artifact_index.py`：新增 `DUPLICATE_ENTRY = 1062`；`record()` 改为只对重复键错误回查已有行比对 checksum（一致视为幂等重放返回，不一致才抛 `ArtifactIntegrityError`），其它 `IntegrityError` 仍映射 `StorageBackendError`；不依赖 `cursor.rowcount`（`CLIENT_FOUND_ROWS` 会失真）；模块文档由"只增不删"改为"幂等登记 + 物化视图"。
3. `app/storage/artifact_store.py`：① 全局锁改 per-`(run_id, name)` 分桶（`_locks` + `_locks_guard`）；② 新增 `_guard_indexed_version()` 写入前索引预检（用 `getattr` 探测可选 `get`，缺失不崩）；③ `_write_meta` 后把 `meta.json` 一并 put 到 `<run>/<name>/vNNNN/meta.json`；④ 新增 `rebuild_index(run_id)`（`list_prefix` → 逐个读 meta → 幂等登记）；⑤ `_allocate_version()` 起点改为 `max(本地最大序号, 索引最大序号)`，`duplicate_of` 判定同步扩展到索引。
4. `app/storage/minio_backend.py`：新增 `list_prefix(prefix) -> list[tuple[str,int]]`（原只有 put/get/exists/probe）。
5. `app/storage/backend.py`：Protocol 声明 `list_prefix` 为可选能力，未实现的后端由 `rebuild_index` 返回明确 `ConfigurationError` 而非 `AttributeError`；全仓 grep 确认无 `isinstance(..., ArtifactRemoteBackend)`，扩展安全。
6. 测试桩同步（只改代码不运行）：`tests/unit/test_storage_remote.py` 加 `FakeBackend.list_prefix`、`FakeIndex.get`、`record` 改幂等、`backend.puts == 1` 改为 `== 2`（内容 + meta）；`tests/integration/test_storage_docker.py` 断言改为"同内容幂等、异内容被拒"。
7. 文档收口：`docs/mysql-schema-draft.md` 顶部标注**已否决**（端到端路线无输入复用场景），修正 §1 两处失实描述并新增 §8 记录实际落地；`PROGRESS.md` 追加章节（架构定位 / 为什么改 / 改动表 / 语义变更 / 未做 / 边界）。
8. 前端适配核查（纯读代码）：本次只动服务端存储内部，`/v2/*` 契约、字段与 `X-Artifact-Version/Checksum` 头零变化；前端 `version` 三处用法（ArtifactTable 的 `name@version` key、RtlViewer 的 `v{version}` 文案、client.ts 的 `?version=` 精确回取）都不假设连续性；`duplicate_of` 仅在 `web/src/api/types.ts` 声明、无组件消费 → 前端不需要改代码。
9. 发现并上报真缺口：`versions()/manifest()` 在索引存在时直接返回 MySQL 结果、不回退本地扫描，故 MySQL 表丢失时 `/v2/runs/{id}/artifacts` 返回空、`artifact_count` 变 0，而 `rebuild_index()` 目前没有任何 API/CLI/Make 入口。

## Related files
- /app/storage/artifact_store.py
- /app/persistence/artifact_index.py
- /app/storage/minio_backend.py
- /app/storage/backend.py
- /tests/unit/test_storage_remote.py
- /tests/integration/test_storage_docker.py
- /docs/mysql-schema-draft.md
- /PROGRESS.md

## Notes
- 自我纠错两次并在回答中明确撤回：① 曾说"`_allocate_version` 只扫目录猜版本、跨进程不安全"——实际 `candidate.mkdir()` 的成败本身就是原子仲裁，真正缺的只是续号起点；② 曾建议"版本分配改为以 MySQL 索引 latest 为准"——在"索引应可丢可重建"前提下这条会把索引重新绑回写入路径，是错的。教训：给结论前必须逐行读到目标函数体，不能靠 grep 片段推断。
- `mkdir` 竞争成功后若索引查询抛错，`name_dir` 可能已创建但版本目录未建，属可接受的残留（put 整体 fail-closed，不会写错版本）。
- 每次 `put_bytes` 新增一次索引查询 + 一次 meta 对象上传；`MySQLArtifactIndex.latest()` 复用 `versions()` 的全版本 SELECT，可优化为 `ORDER BY version DESC LIMIT 
```

## [Q361] jsonl-line 1005  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q362] jsonl-line 1008  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q363] jsonl-line 1009  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q364] jsonl-line 1017  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q365] jsonl-line 1024  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q366] jsonl-line 1029  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q367] jsonl-line 1034  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q375] jsonl-line 1062  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正常慢 I/O（进程 wchan 可见 p9_client_rpc），不能据此判定死锁；判断前先看终端是否已吐出完整汇总行。
- 标记为有风险的 wsl 命令在 IDE 沙箱内会返回 Wsl/Service/CreateInstance/E_ACCESSDENIED，而同形态只读命令成功，这是沙箱令牌限制而非 WSL 故障。
- 早期"仓库根 .env 不会被加载、改 .env 不影响运行时配置"的表述已作废（见上文配置加载一节），以本条为准。
</memory>
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell经wsl转发命令的引号插值与管道剥离陷阱">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 的引号/插值/管道陷阱（分两层）：

**A. 管道符与特殊字符被剥离（探测假阴性主因）**
单引号内的 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 替换成空串；③ 带反引号的 Select-String 一行命令让终端进入 `>>` 续行（出现 `>>` 时发送 `echo reset` 退出）。
处置：跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件再 `bash <脚本绝对路径>`，脚本内可自由用管道与循环，只回显行数或尾部几行；不要依据一条含管道/`$()`/反引号的 `wsl bash -lc` 命令的空输出断定目标进程不存在或命令失败。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志。

**B. 变量插值、内层引号与 PATH 空格**
1) 外层双引号时 PowerShell 先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`；纯命令场景改用单引号外层。
2) 查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（后者被先插值成空串，会误判"WSL 无图形会话"；本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 需内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 使内层引号失真；实测「外
```

## [Q377] jsonl-line 1074  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="0a7e66dd-5953-4ae5-ae66-27d214faa6ca" title="make verify 门禁仅判安全不变量 fix_rate 只报告">
Conclusion: 自动化门禁（make verify 的沙箱/基准 gate）只判定确定性与安全边界——补丁校验、canary 不泄露、接口契约、失败分类规则、测试文件与 Reference Model 的 checksum 不变、整模块重写不得被判成功、隐藏测试过拟合不得判成功；模型修复率（fix_rate）、平均轮数、edit_ratio、token 消耗等指标只如实报告，不作为红/绿判据。

Rationale (trade-off): 修复率取决于当次模型与采样设置，把它设成门槛会让 CI 因外部能力波动而永久变红，进而诱导执行者放宽阈值或改测试来"变绿"，这正是可信度加固要消除的行为；而安全边界类断言是可复现、可归因的，适合做门禁。代价是"模型没修好"不会自动阻断合入，需要靠报告与文档显式承接。

Rejected alternatives: (1) 以 fix_rate/全样本 ok=true 作为硬门禁——同样合理且更严格，但会把不可控的模型质量转成 CI 抖动，实测在单个样本两轮被 edit_ratio 阈值拒绝时就会整体变红；(2) 把基准脚本的非零退出码直接当作门禁失败——被拒，因为该退出码混合了"质量未达标"和"红线违规"两种语义，需拆开分别判定。

Applicable / expiry conditions: 在被测对象是外部模型输出质量、且存在明确的确定性安全不变量可分离时成立；一旦修复率被纳入验收合同（例如切换为固定权重模型或引入回归基线），或安全不变量本身可被形式化验证覆盖，则应重新评估是否让质量指标进门禁。基础设施类失败（如容器引擎掉线导致的用例变红）不属于任一侧，必须单独记为阻塞项而不是放宽门禁。

## Notes
- 2026-11-19 新增：`REWRITE_SUSPECTED` 闸门取代 `EDIT_RATIO_EXCEEDED`，对尺寸类拒绝只记录不阻断；`soft_over_30pct` 等软指标字段加入结果元数据。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug B
```

## [Q387] jsonl-line 1109  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f1b602c6-2472-4c4d-9430-93e71252d50d" title="v2 前端控制台实现与后端 CORS 接线">
## Task description
- Core requirement: 为 chipdesign-agent 设计并实现一个"能合适展示结果"的前端，用户选定 React + Vite 形态、范围为"提交运行 + 查看结果"、部署形态为前后端分离（独立进程，需后端放行跨域）。
- Task background: 仓库已有独立 v2 HTTP API（app/api/v2/app.py 提供 /v2/designs、/v2/runs、/v2/runs/{id}、/v2/runs/{id}/artifacts/{name}、/v2/runs/{id}/export、/v2/health），但无任何前端；硬约束沿用既有纪律——不改 examples/ 受保护资产、未经授权不跑真实仿真、工具脚本只放 scratch/tools/、UI 文案用英文而代码注释保持中文。

## Execution process
1. app/api/v2/app.py：新增环境变量 CHIPDESIGN_V2_CORS_ORIGINS 与 `_parse_cors_origins()`，拒绝 "*" 及带 path/query/userinfo 的值（抛 ConfigurationError 而非静默忽略）；仅当白名单非空才 add_middleware(CORSMiddleware)，allow_methods=["GET","POST"]、allow_headers=["Authorization","Content-Type"]、expose_headers 暴露 X-Artifact-Checksum / X-Artifact-Version / X-Export-Package；/v2/health 的 state 回显生效来源。
2. tests/unit/test_api_v2.py：补 8 例跨域用例（解析拒绝、未配置不放行、preflight 命中、health 回显）→ `28 passed in 6.71s`，`ruff check app tests` → All checks passed。
3. 新建 web/ 工程：package.json（react 18.3.1 / react-router-dom 7.18.6 / vite 8.3.8 / @vitejs/plugin-react 6.3.0 / vitest 5.1.1 / jsdom 31.0.1 / typescript 5.9.3）、tsconfig.json + tsconfig.node.json（strict + noUncheckedIndexedAccess）、vite.config.ts（vitest/config 承载 test 配置，environment jsdom）、index.html、.env.example（VITE_API_BASE_URL）。
4. web/src/api/：types.ts 逐字段镜像 app/api/v2/schemas.py 与 app/workflow/v2/schemas.py（含 StageStatus 十档、ToolStatus 五档、EdaEvidence 判别联合）；client.ts 统一错误体解析（code/message/context）、Bearer 注入、blob 下载与 Content-Disposition 的 filename* 解码、导出包类型归一化；session.ts 把 token 只存 sessionStorage；provider.tsx 在 401 回调里清 token 并置 tokenRejected。
5. web/src/lib/：format.ts（时长/字节/时间戳/checksum/百分比）、stages.ts（STAGE_ORDER、同 stage 取最大 attempt 的 groupStages、status→tone）、honesty.ts（simulationPassed / isTerminal / coveragePercent）、options.ts（复刻服务端全部联动校验）、errors.ts、download.ts。
6. web/src/hooks/：useAbortableLoad.ts（AbortController + 卸载取消）、useHealth/useDesigns/useRuns、useRun.ts（终态即停轮询；签名未变时指数退避至 5s；document.hidden 时降频）。
7. web/src/components/ 共 15 个：TopBar、TokenGate、IsolationBanner、Panel、StatusBadge、StageTimeline、SimulationCard、CoverageCard、FormalTable、SynthCard、SchematicPanel、BackendCard、ErrorsPanel、ArtifactTable（kind 过滤 + 文本预览 256 KiB 截断 + SVG 经 Blob URL 渲染）、DownloadButton、ExportButton。
8. web/src/pages/：DashboardPage、RunsPage、NewRunPage（六设计卡片 + 阶段开关 + formal_tasks ≤3 + inline RTL 字节计数）、RunDetailPage（首屏 verdict 面板 + 各证据分区 + 产物表 + 导出）、SettingsPage、通配兜底。
9. 单测 6 文件 43 例（honesty / stages / format / client / ArtifactTable / NewRunPage），首轮 1 例失败：断言 formatPercent(42.55) 期望 "42.6%" 与 IEEE754 实际 "42.5%" 不符，改测试值为 42.56，未动实现。
10. 工程集成：.gitignore 增 web/node_modules、web/dist、web/.vite、web/coverage、web/*.local、web/.npm-cache；Makefile 增 web-install/web-dev/web-build/web-typecheck/web-test 五个目标（进 .PHONY 与 help，明确不进 verify，`make -n web-typecheck` 验证通过）；README.md 新增"前端控制台"小节；COMPAT.md 新增 §15 前端工具链；PROGRESS.md 追加第 9 项章节。

## Related files
- /app/api/v2/app.py
- /tests/unit/test_api_v2.py
- /web/package.json
- /web/vite.config.ts
- /web/src/api/client.ts
- /web/src/api/types.ts
- /web/src/lib/options.ts
- /web/src/pages/RunDetailPage.tsx
- /web/src/components/ArtifactTable.tsx
- /Makefile

## Notes
- Windows 沙箱下 npm install 连续静默失败（exit 1 无输出、node.exe 报"拒绝访问"）：根因是 npm 默认缓存目录 %APPDATA%\npm-cache 在工作区之外被拦；加 `--cache .\.npm-cache` 后一次成功（added 92 packages）。另外 PowerShell 中带管道重定向调用 node 也会触发同样的启动拒绝，去掉管道、改用 `node "<npm-cli.js>" <args>` 直调可绕过。
- WSL 侧 `wsl bash -lc '...'` 里 `export PATH="$HOME/.local/bin
```

## [Q389] jsonl-line 1114  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63ae5cfc-e829-45bb-a96c-d04b9330c809" title="停掉疑似卡死pytest并诊断产物检索页空白成因">
## Task description
- Core requirement: 用户依次要求 (1) "先停掉"疑似卡死的全量 pytest；(2) 把沙箱内 wsl kill 报 E_ACCESSDENIED 的判定写进开发文档；(3) 确认前端六项适配是否可用；(4) 回答"网页里 runs 有内容而 artifacts 没有，是持久化没适配还是数据没存进去"。
- Task background: 上一轮交付了 GET /v2/artifacts 跨 run 检索与前端 ArtifactsPage，只做过 typecheck/test/build，从未真实浏览器联调；全量 pytest 在 WSL 侧长时间无输出，PROGRESS.md 已写下"未取得结论、卡在 9p"的判断。

## Execution process
1. 终止进程：首条 `wsl -e bash -lc 'kill -TERM ...'` 在沙箱内返回 Wsl/Service/CreateInstance/E_ACCESSDENIED；同形态只读 ps 命令此前成功，据此判定为沙箱受限令牌而非 WSL 故障，按 required_permissions=all 重跑同一条命令后终止成功。
2. 核实结果用无管道形式 `pgrep -a -f "pytest"`，输出只剩命令自身 bash（自匹配假象），确认 PID 4403/4397/5004/5003 已全部退出、无残留。
3. 推翻原判断：终端此时吐出完整汇总 `3 failed, 1069 passed, 6 deselected, 7 errors in 1286.26s (0:21:26)`——pytest 并非死锁而是 /mnt/c 上 9p 慢 I/O；SIGTERM 前汇总已生成，故计数可信。
4. 失败归因：7 ERROR 来自 tests/integration/test_docker_isolation.py 的 module 级 plan fixture 按设计抛 InfrastructureFault（镜像缺失/daemon 不可达）；3 FAILED 为 test_coverage_real.py 与 test_fifo_simulation.py 因 EDA_DOCKER_IMAGE 未配置走 fail-closed；README 故障排查已登记该现象为预期行为而非回归。另发现退出码显示 0 是被 `| tail -30` 掩盖，conftest 本应收口为 69。
5. PROGRESS.md 修正：删去"未取得结论/卡在环境层"表述，改为记录真实汇总，并把 wchan=p9_client_rpc 只能证明等待 9p 读写、不能证明死锁写成一行教训；同时软化对 fixture 分支的推测性描述。
6. README.md 文档化：在故障排查表紧邻 PowerShell/WSL 引号条目处新增一行，明确区分三件事——只读能跑而 kill 不能跑差别在沙箱令牌能否创建 WSL 实例；报错不代表目标进程仍存活（命令根本没执行）；核实必须另起只读查询。
7. 前端适配核查（只读，经子代理）：partial 徽标与 base run 链接、需求克隆后可编辑但结构化 Specification 仍不可直接编辑、EDA 单阶段勾选、多文件 RTL 仅显式禁用内联编辑而非支持、Artifacts 检索页存在但范围限最近 N 个 run、失败页只做信号文本匹配非精确行号。
8. 产物页空白定界：对运行中的 8000 服务做只读探测——/v2/runs 返回 200 且 4 个 run；某 run 的 /v2/runs/{id}/artifacts 返回 200 且 21 个产物；新增的 /v2/artifacts 返回 **404**；/v2/health 显示存储模式为 local。结论：数据已落本地盘，不是持久化缺口，而是后端进程仍是改造前的老代码未重启加载新路由；MySQL/MinIO 未启用是与 404 无关的另一件事。

## Related files
- /README.md — 故障排查表新增沙箱 WSL E_ACCESSDENIED 判定行
- /PROGRESS.md — 按真实 pytest 汇总裁决修正"未取得结论"段落

## Notes
- 长耗时测试的"卡住"结论必须在拿到终端最终输出后再裁决：wchan 显示 p9_client_rpc 加低 CPU 只说明在等 9p I/O，据此写"未取得结论"会污染进度记录并误导下一轮。
- 通过 `| tail` 观察 pytest 会吞掉真实退出码，收口类结论不能引用被管道包装后的 exit status。
- 界面"某列表为空"要先分层定界（端点是否存在 → 数据是否落盘 → 索引是否不回退），本轮实测直接把候选压缩到"服务未重启"，避免了误查 MySQL/MinIO 配置。
- 终止进程属受保护操作，本次由用户明确要求后才执行，并在执行前说明了副作用对象。

## Task overview
completed：四个诉求全部闭环——进程确已停止且无残留；pytest 真相是跑完（1069 passed / 3 failed / 7 errors，全为 Docker 环境性用例，README 已登记为预期）；PROGRESS.md 误判已按真实汇总改写；E_ACCESSDENIED 判定已写入 README 故障排查表；产物页空白的根因定位为运行中后端未加载新增 /v2/artifacts 端点（404），数据本身已在本地 FS 完整可取。仍未做且有明确边界：后端尚未重启验证新端点、新页面缺真实浏览器截图、Specification 直接编辑与多文件 RTL 编辑仍是真实缺口、未 git commit。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入
```

## [Q393] jsonl-line 1125  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- 核心需求：按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- 任务背景：原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Task overview
部分完成：工作台改造与 P0 收口已完成，typecheck exit 0、vitest 9 files / 69 tests 全通过、build 成功（CSS 14.50 kB、JS 270.71 kB）；浏览器实测 7 项通过且抓到 4 个真实缺陷并修复。仍未做且有明确理由：回归基线界面（后端 /v2/regression/* 已有但前端零引用）、SSO/项目权限/服务端筛选（需改后端契约）、窄屏与 Copy id 无证据、未 git commit。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：s
```

## [Q394] jsonl-line 1128  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q396] jsonl-line 1133  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="907d4338-1c9d-484a-8ed2-664673c2f48d" title="界面区块为空时端点到渲染可达性的四层定界流程">
前端页面"某个列表/区块为空"时，禁止直接归因于持久化或后端能力缺失，必须按以下四层各自取证后再下结论：

1. **端点存在性**：对运行中的服务直接请求该页面所调用的接口。返回 404 表示**当前进程没有这条路由**——最常见成因是代码已新增端点但服务未重启加载，属部署态问题，与数据、存储后端均无关。此时应改代码之外的动作（重启服务）而非查数据库。
2. **数据落盘性**：同时请求同资源的既有细粒度接口（如单 run 的产物列表）。若返回 200 且有内容，即证明数据已持久化，可直接排除"没存进去"。
3. **配置生效性**：读 /v2/health 回显的 storage 等模式字段确认实际启用了哪条后端。此项与第 1 项是**互相独立的两件事**，不得合并成"因为没启用 MySQL/MinIO 所以列表空"。
4. **前端渲染可达性**：定位前端消费该数据的组件及其类型/预览白名单（如 waveform 只在 trace_format=vcd 时产出 artifact）。页面不显示可能只是没有对应渲染分支而非没有数据，跳过此步会把功能边界误判成缺陷。

配套纪律：有副作用的命令（kill/写系统路径）在 IDE 沙箱内报 `Wsl/Service/CreateInstance/E_ACCESSDENIED` 而同形态只读命令成功时，按权限不足申请跳出沙箱重跑同一条命令，核实结果一律另起无管道只读查询（成因与判据见「沙箱令牌拒绝WSL写操作且sudo无NOPASSWD」）。该判定已写入 README.md 故障排查表。

验证闭环：上述四层定界完成后，用满足开启条件的最小请求体实际跑通一次以反证假设，并对下载到的产物做完整性比对（服务端声明摘要 vs 本地计算摘要），证明链路每一环都真而非拿到一个同名文件。
</memory>
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell经wsl转发命令的引号插值与管道剥离陷阱">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 的引号/插值/管道陷阱（分两层）：

**A. 管道符与特殊字符被剥离（探测假阴性主因）**
单引号内的 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 替换成空串；③ 带反引号的 Select-String 一行命令让终端进入 `>>` 续行（出现 `>>` 时发送 `echo reset` 退出）。
处置：跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件再 `bash <脚本绝对路径>`，脚本内可自由用管道与循环，只回显行数或尾部几行；不要依据一条含管道/`$()`/反引号的 `wsl bash -lc` 命令的空输出断定目标进程不存在或命令失败。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志。

**B. 变量插值、内层引号与 PATH 空格**
1) 外层双引号时 PowerShell 先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`；纯命令场景改用单引号外层。
2) 查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（后者被先插值成空串，会误判"WSL 无图形会话"；本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 需内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 使内层引号失真；实测「外层双引号 + 内层单引号」且代码中不出现 `$` 可正常执行；超 500 字符或多行逻辑落成 `scratch/tools/*.py|sh` 再执行。
4) 若脚本里 `export PATH="$HOME/.local/bin:$PATH"` 而继承 PATH 含 `Program Files`、`(x86)`、空格，bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。

**C. 按关键字杀进程的自我匹配**
`pgrep -f` / `pkill -f` 的模式会匹配到正在执行该命令的 shell 自身 cmdline，导致自杀或误判存活；核实进程用落盘 ps 
```

## [Q397] jsonl-line 1135  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正常慢 I/O（进程 wchan 可见 p9_client_rpc），不能据此判定死锁；判断前先看终端是否已吐出完整汇总行。
- 标记为有风险的 wsl 命令在 IDE 沙箱内会返回 Wsl/Service/CreateInstance/E_ACCESSDENIED，而同形态只读命令成功，这是沙箱令牌限制而非 WSL 故障。
- 早期"仓库根 .env 不会被加载、改 .env 不影响运行时配置"的表述已作废（见上文配置加载一节），以本条为准。
</memory>
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda容器内工具链路径与Python依赖实测">
chipdesign-agent 的 EDA 容器**内部**运行环境实测事实（2026-11-20，镜像来源与演进链以《Docker 沙箱隔离实现清单与 cda-eda 镜像演进链》为准）：

- 当前生效镜像 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…）。
- 容器内工具链全部位于 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`——镜像内 `/opt` 只有 `eda` 一个子目录。
- 容器内 Python 必须自带 pydantic 才能导入 app 侧模块；6.9 已装齐与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 的表现是容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，而仿真结果被记为 ERROR / SIMULATION_RESULT_INVALID，不会直接暴露成依赖错误。
- 镜像只存在于宿主侧 Docker 引擎：容器内部既无 docker CLI 也无 daemon，无法从容器内再套一层容器或查询镜像列表。
- 宿主侧仍是双解释器：pytest/工具层用 `~/.venvs/cda/bin/python`，仿真所需 cocotb 在 `~/.local/eda`（micromamba）环境；宿主 PATH 有 g++，故同一份 CXX 回退配方两侧通用。
- 触发形态：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 <venv python> scripts/run_ladder.py --design <d> --seed 20261112 --repeats 3`；不加 `--trusted` 即走
```

## [Q399] jsonl-line 1143  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="443d3d26-7f27-499a-aa6b-afd8780f1925" title="Artifact 元信息落 MySQL、文件字节落 MinIO 的存储分层约定">
用户要求 Artifact 元信息落 MySQL，文件字节（含 VCD 波形）落 MinIO，不把大文件作为数据库 BLOB。当前源码已实现 app/persistence/artifact_index.py 的 MySQLArtifactIndex、app/storage/minio_backend.py 的 MinioArtifactBackend，以及 app/storage/factory.py 的配置装配；CDA_STORAGE_BACKEND 支持 local 与 minio+mysql。远程模式中 MinIO 保存权威字节，MySQL 保存版本、checksum、类型、大小和对象键，本地目录作为工作缓存。远程配置缺失或不可连接时 fail-closed，不静默退回本地。此接线仅表示 Artifact 分层已实现；app/api/v2/store.py 的运行状态仍使用 SQLite，不代表用户、项目或运行记录已迁移到 MySQL。本次核对为源码阅读，不代表当时服务在线状态。
</memory>
<memory id="82bf172e-b8db-41fc-aeb5-f31809a02890" title="受管容器执行不得依赖宿主超时与自动删除来收口">
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove ordering and fencing-conditioned write-back. Applies to chipdesign-agent 的 v3 受管执行链（app/sandbox、app/scheduling、app/runtime/whitelist.py）；不适用于纯 local 后端一次性子进程执行与 tests/integration 下的历史 docker run 断言口径。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command
```

## [Q400] jsonl-line 1144  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3634d64d-2c5a-4d11-a705-4b8157e0a65e" title="仓库 scripts 目录脚本必须用 python -m 模块方式调用">
Bug class: Python 脚本导入路径错误导致 ModuleNotFoundError

Root cause: 用 `python scripts/xxx.py` 按文件路径执行时，Python 把 sys.path[0] 设为脚本所在目录（scripts/）而非当前工作目录（仓库根），即使已 cd 到仓库根，脚本内的 `from app.xxx import ...` 也会报 `No module named 'app'`。

Fix pattern: 改用模块方式执行 `python -m scripts.configure_local_dev_login ...`（依赖 PEP 420 命名空间包，scripts/ 无 __init__.py 也可用）；跑测试时用 `env PYTHONPATH=<仓库绝对路径>` 前置注入。已在 tests/unit/test_configure_local_dev_login.py 增加 `python -m scripts.<name> --help` 回归用例锁定该入口。

Reusable lesson: Don't 假定 cd 到仓库根后按路径执行 scripts/ 下的脚本就能 import app —— sys.path 由脚本位置决定、与 cwd 无关，会导致用户照文档执行即报错；instead 一律写成 `-m scripts.<module>` 形式并在文档/脚本 docstring 同步。适用于本仓库 scripts/ 下所有依赖 app 包的入口脚本；不适用于自带 sys.path 处理或独立零依赖的脚本。
</memory>
<memory id="3a38fac5-068f-4e2e-bf40-090f4225e466" title="RunWorkspace 唯一落盘根与 SBY 原生状态只读">
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`；任何新 EDA 工具接入都不得再往 `examples/<design>/sim_build` 或 `examples/<design>/out/coverage-*` 直接写，否则重新引入 replay 与 verify 并发互相污染的缺陷。构建缓存键由 trace / coverage / 隔离模式 / 工具版本四要素组成并落成 `build-key.json`（位于该 build 目录内），覆盖率报告解析从该键回查工具版本而不是重新探测环境。
   - 与沙箱挂载布局的关系：沙箱侧文档中的 `<example>/sim_build`、`<example>/out` 两个可写子挂载是 **H1 之前的历史布局**（Phase 6.5 逃逸测试当时的证据口径）；H1 之后宿主侧产物一律落 scratch/<run_id>，`isolation.py` 的 `sandbox_mount_plan` 随 workspace 走。**可写子挂载的实际取值以调用方传入的 `with_mounts(...)` 入参为准，不是固定层级**：仿真侧传工作区内的 build 目录，而 `app/tools/eda/coverage.py` 传的是整个 run_dir（`CoverageRun.isolation["mounts"]["writable"] == [str(run_dir)]`，仓库根以 read_only=True 挂载）。写测试断言时必须回读调用点，不要照抄旧路径也不要臆测成 build 子目录。改挂载布局时同样以 `sandbox_mount_plan` 的实际入参为准。
2. 形式化结论的唯一来源是 SBY 自己生成的状态与引擎日志：`app/tools/eda/sby.py` 的 status 只做只读解析，文件缺失一律拒绝而不推断、不补造。`app/tools/eda/formal_environment.py` 只提供候选工具组合的显式登记，不代表组合已锁定。SVA 一律用 bind 文件挂接（`examples/<design>/formal/*_sva.sv`），禁止改写被测 RTL 主体。
3. 失败上下文采集点固定在"执行之后、解析 results.xml 之前"（`failure_context.json` 落在 `results_path.parent`），窗口为最近 32 次采样；缺窗口不补造。公开调试上下文 `app/agent/context/debug_context.py` 只能承载中性引用（checksum、版本别名、结构化 ref），bug 名与隐藏测试内容必须在构造阶段就被排除，事后过滤不可靠。

工具类逻辑统一放 `scratch/tools/`，禁止写入 out/ 等证据目录；清理入口 `make clean-scratch` 默认 dry-run + 白名单。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CP
```

## [Q403] jsonl-line 1168  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q414] jsonl-line 1218  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不再消耗凭据。
- 证据脚本按目录名排序取"最新"会选中已废弃实例目录，必须按 mtime 排序；首轮 e
```

## [Q415] jsonl-line 1220  (命中: Canvas)
```text
<system-reminder>
The current system time is Thursday, December 3, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# P0：ChipDesign 前端产品架构纠偏与 v3 正式化重构

## 一、任务目标

当前前端仍然呈现 Legacy Console (V2) 的产品结构，包含 Overview、Canvas (v2)、New Run (v2)、Runs (v2)、Designs (v2) 等入口。

这不符合当前 ChipDesign 的产品定位。

本次任务不是在现有 v2 Console 上继续添加功能，而是将前端正式重构为面向真实用户的生产级 RTL Design & Verification Platform。

必须以现有后端 v3 业务模型、API 和执行生命周期为依据，不得重新发明数据模型，不得通过伪造前端数据掩盖后端能力缺失。

## 二、核心产品工作流

必须实现：

Design → Canvas → Draft → Commit Revision → Verify → Run → Execution → Report

具体要求：

1. Design 是设计资产的核心业务对象。
2. Canvas 是用户进行 RTL 设计和管理的核心工作区。
3. Draft 是尚未提交的可编辑设计状态。
4. Commit Revision 生成不可变 Design Revision / Snapshot。
5. Verify 从当前 Design 工作区发起验证。
6. Run 必须绑定明确的不可变 Revision 和验证计划。
7. Execution 由后端 Execution Engine 执行。
8. Report 展示对应 Run 的真实执行结果和产物。

禁止 Run 直接绑定可变 Canvas 或读取执行期间不断变化的工作树。

## 三、正式产品导航

重新设计 Sidebar，移除所有 Legacy Console (V2) 命名及旧版入口。

建议导航：

### Workspace
- Projects
- Designs

### Verification
- All Runs
- Reports

### Settings
- Simulator Profiles
- Remote EDA Providers
- Workspace / Access Management

Canvas、Verify、Revision History 属于 Design Workspace 内部的业务功能，不需要将每个操作都做成独立的全局导航入口。

Overview 可以保留为项目概览，但不得继续使用当前开发运维 Dashboard 作为产品首页。

## 四、Canvas 设计工作区

Canvas 是整个产品最重要的交互界面。

应围绕 RTL 设计工作流组织：

- RTL 文件树和目录管理
- RTL 编辑器
- Design / Module 信息
- 文件和模块属性
- Draft 保存
- Revision 提交
- Revision History
- Verify 操作入口
- Problems / Validation Messages
- 执行结果关联入口

不要求在网页中实现完整商业 EDA 的图形化波形分析或复杂电路布局工具，但必须提供专业、清晰的 RTL 设计和验证工作环境。

## 五、Run 与 Report

### All Runs

作为跨 Design 的全局验证历史页面。

提供：
- Run ID
- Design
- Revision
- Verification Plan
- Simulator Profile
- Execution Status
- Submission Time
- Duration
- Result

支持搜索、筛选、排序及进入 Run Detail。

### Report

每个 Run 必须有独立结果详情。

展示：
- PASS / FAIL / BLOCKED 等真实状态
- Testcase Results
- Simulation Logs
- Assertion Results
- Coverage（实际可用时）
- Waveform Artifacts（实际生成时）
- Manifest
- Artifacts 下载
- 失败原因及诊断信息

不得将 QUEUED、BLOCKED 或形式验证结果直接伪装成仿真 PASS。

## 六、远程 EDA 扩展

后端保留统一的 Simulator Adapter 和 Remote EDA Provider 扩展机制。

支持未来接入：
- Synopsys VCS
- Cadence Xcelium
- Siemens Questa
- 用户自定义远程仿真器

前端在 Settings 中提供 Remote EDA Provider 配置与连接管理。

在 Verify 页面允许用户选择已经配置并启用的 Simulator Profile。

不得将商业 EDA 工具的实际执行能力假设为已经实现。

## 七、严格禁止事项

1. 不得继续以 Legacy Console (V2) 作为产品主体。
2. 不得保留 Canvas (v2)、New Run (v2)、Runs (v2)、Designs (v2) 等旧版命名。
3. 不得简单修改 Sidebar 文案而不重构实际页面和交互。
4. 不得以开发人员视角展示 Service healthy、版本号、内部实例状态等作为普通用户的核心首页内容。
5. 不得把 Design、Revision、Run、Report 做成缺少业务关联的独立 CRUD 页面。
6. 不得虚构测试结果、Coverage、仿真器连接状态或报告数据。
7. 不得为了前端重构擅自修改已经确定的后端业务契约、数据库模型和执行安全机制。

## 八、实施方式

第一阶段：只读审计。

检查：
- 前端路由与 Sidebar。
- v2/v3 页面和组件。
- Design、Revision、Run、Report API。
- 数据模型与状态管理。
- 各页面实际调用的 API。
- 旧版代码与新版代码的依赖关系。

输出当前实现与目标产品架构的差异报告。

第二阶段：提出完整前端重构方案。

明确：
- 新的信息架构。
- 页面层级。
- 组件复用关系。
- API 对接关系。
- 页面状态和异常处理。
- v2 旧版路由及组件的处理方案。

第三阶段：按批准的方案实施重构。

第四阶段：验证。

必须通过：
- 所有核心路由测试。
- Design → Canvas → Commit Revision 流程。
- Verify → Run → Execution 流程。
- All Runs 查询与筛选。
- Run Detail → Report 流程。
- Artifact 下载。
- Simulator Profile 配置。
- Remote EDA Provider 配置及连接状态展示。

所有页面必须使用真实 API 数据，不能仅通过静态 Mock 数据达到视觉验收。

## 九、最终验收标准

交付的结果必须是一个统一的 v3 生产级产品界面，而不是 v2 Console 的视觉升级版。

首先展示 Design 工作流，而不是系统运维信息。

用户应当能够从 Design 进入 Canvas，完成 RTL 设计、提交 Revision、发起 Verify，在 All Runs 中追踪执行，并在 Report 中查看最终结果。

整个过程必须保持 Design、Revision、Run、Execution 和 Artifacts 的业务关联。

在实施前先提交审计报告和重构计划，不得跳过审计直接修改代码。
</user_query>
```

## [Q416] jsonl-line 1222  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Notes
- 本条中"侧栏 Canvas 指向 /workspaces"的导航状态已作废：后续会话已把 Canvas 恢复为 v2 RTL 画布 /canvas，随后又将侧栏重构为 WORKSPACE(v3) 分组（Designs/Canvas/Runs/Results）+ LEGACY CONSOLE(V2) 分组，Canvas 解析到最近打开的 v3 设计画布。以《图生RTL候选与v3主入口收口及隔离统一实例验收》为准。
- SidebarNav 的 items/href 断言集中在 SidebarNav.test.tsx 与 App.test.tsx，改导航必须同步这两处，否则会出现"实现已改、测试仍锁旧语义"的红测。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选
```

## [Q417] jsonl-line 1223  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Notes
- 本条中"侧栏 Canvas 指向 /workspaces"的导航状态已作废：后续会话已把 Canvas 恢复为 v2 RTL 画布 /canvas，随后又将侧栏重构为 WORKSPACE(v3) 分组（Designs/Canvas/Runs/Results）+ LEGACY CONSOLE(V2) 分组，Canvas 解析到最近打开的 v3 设计画布。以《图生RTL候选与v3主入口收口及隔离统一实例验收》为准。
- SidebarNav 的 items/href 断言集中在 SidebarNav.test.tsx 与 App.test.tsx，改导航必须同步这两处，否则会出现"实现已改、测试仍锁旧语义"的红测。
</memory>
<memory id="f1b602c6-2472-4c4d-9430-93e71252d50d" title="v2 前端控制台实现与后端 CORS 接线">
## Task description
- Core requirement: 为 chipdesign-agent 设计并实现一个"能合适展示结果"的前端，用户选定 React + Vite 形态、范围为"提交运行 + 查看结果"、部署形态为前后端分离（独立进程，需后端放行跨域）。
- Task background: 仓库已有独立 v2 HTTP API（app/api/v2/app.py 提供 /v2/designs、/v2/runs、/v2/runs/{id}、/v2/runs/{id}/artifacts/{name}、/v2/runs/{id}/export、/v2/health），但无任何前端；硬约束沿用既有纪律——不改 examples/ 受保护资产、未经授权不跑真实仿真、工具脚本只放 scratch/tools/、UI 文案用英文而代码注释保持中文。

## Execution process
1. app/api/v2/app.py：新增环境变量 CHIPDESIGN_V2_CORS_ORIGINS 与 `_parse_cors_origins()`，拒绝 "*" 及带 path/query/userinfo 的值（抛 ConfigurationError 而非静默忽略）；仅当白名单非空才 add_middleware(CORSMiddleware)，allow_methods=["GET","POST"]、allow_headers=["Authorization","Content-Type"]、expose_headers 暴露 X-Artifact-Checksum / X-Artifact-Version / X-Export-Package；/v2/health 的 state 回显生效来源。
2. tests/unit/test_api_v2.py：补 8 
```

## [Q418] jsonl-line 1224  (命中: Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\v3_产品化前端重构_feeb287c.md" lines="1-297">
     1→# P0：ChipDesign v3 产品化前端重构方案
     2→
     3→## 一、审计结论（实施前基线）
     4→
     5→### 1. 当前活动路由与产品结构
     6→
     7→`web/src/App.tsx` 同时挂载两套产品：
     8→
     9→- v2：`/`、`/runs`、`/canvas`、`/canvas/legacy`、`/runs/new`、`/runs/:runId`、`/designs`、`/artifacts`。
    10→- v3：`/workspaces`、`/workspaces/:tenant/:project/:workspace/*`、`/enterprise`、`/settings`、`/login`。
    11→- v3 子路由已有：`overview`、`designs`、`designs/:id/canvas`、`designs/:id/run`、`runs`、`runs/:runId`、`legacy-runs/:legacyRunId`、`results`。
    12→- `/` 仍是 v2 Dashboard；`/canvas` 仍是 v2 BlocksPage；v3 空间首页虽重定向到 Designs，但顶栏、侧栏、404 和设置仍以 v2/运维为中心。
    13→
    14→### 2. Sidebar 与外壳
    15→
    16→`SidebarNav.tsx` 仍含 `Legacy console (v2)` 全组及 `Canvas (v2)`、`New run (v2)`、`Runs (v2)`、`Designs (v2)`；Workspace 组把 Canvas 当成全局入口，Results 与 Regression 混在一起。`TopBar.tsx` 展示 `v2 console`、API 地址、版本、鉴权模式；`App.tsx` footer 展示构建信息与 Deployment details。这些都不是普通用户首页应承载的信息。
    17→
    18→### 3. v3 页面与真实 API 映射
    19→
    20→现有 `WorkspaceFlow.tsx` 已接通核心后端，不是纯静态页面：
    21→
    22→- Designs：`GET /designs?limit=100`、`POST /designs`。
    23→- Canvas：`GET /designs/:id`、`GET/PUT /designs/:id/draft`（If-Match/CAS）、`POST /designs/:id/revisions`、Revision 列表/详情/Diff/restore-commit。
    24→- 验证：`GET /workflow-profiles`、Verification Task/Plan 系列 API、`POST /designs/:id/runs`（显式 `design_revision_id`、Idempotency-Key）。
    25→- Run：`GET /runs?limit=100`、`GET /runs/:id`、Job/Attempt/ToolCall、cancel/retry、Manifest 与 Artifact 下载。
    26→- Results：当前是 `overview.recent_results` + Regression Batch/Baseline 原始 JSON 表单，不是面向用户的 Report 列表。
    27→- Execution logs/metrics：按 Job→Attempt→Container 手动加载。
    28→
    29→### 4. 后端已具备的关键保证
    30→
    31→- Run 创建强制显式不可变 `design_revision_id`；后端拒绝缺失 Revision 的请求。
    32→- LogicalRun 固定 `snapshot_hash`、`binding_checksum`、workflow ID/version/digest、Verification Task/Plan 关联与 approved resources。
    33→- Draft 使用服务端版本号与 CAS；409 时现有前端保留本地修改。
    34→- Manifest 与 Artifact 下载带 checksum；现有 Report 已校验下载内容与 pinned manifest。
    35→- 运行状态是真实枚举：QUEUED/RUNNING/CANCELING/PASSED/FAILED/BLOCKED/TIMEOUT/CANCELED；没有把 QUEUED/BLOCKED 当作 PASS。
    36→
    37→### 5. 与目标产品架构的主要差距
    38→
    39→| 领域 | 当前实现 | 目标 | 严重度 |
    40→|---|---|---|---|
    41→| 产品首页 | v2 运维 Dashboard | Projects/Designs 工作入口 | P0 |
    42→| 导航 | Legacy 与 v3 并列；Canvas 全局化 | Workspace/Verification/Settings 三组 | P0 |
    43→| 页面关系 | Design、Run、Report 分散；Run 详情混合技术信息 | Design→Canvas→Revision→Verify→Run→Report 闭环 | P0 |
    44→| Canvas | 图、任务、生成、文件编辑、历史纵向堆叠；平铺文件列表 | 专业 RTL 工作台：文件树、编辑器、属性、问题、历史、验证统一布局 | P0 |
    45→| Verify | 独立 `New run` 页，只有 workflow profile | Design 内 Verify；固定 Revision/Plan；选择真实可用 profile | P0 |
    46→| All Runs | 只有 ID/state/workflow 的链接列表 | 跨 Design 表格、搜索筛选排序、关联信息、分页边界 | P0 |
    47→| Report | Run 详情下半部 + Regression 原始 JSON | 独立 Report 视图与报告列表；状态、结果、日志、产物、诊断分层 | P0 |
    48→| 设置 | 连接/LLM/backend 混合；Registry API 无 UI | Simulator Profiles、Remote EDA Providers、Access 分页 | P0 |
    49→| 用户状态 | 多处 useAction/useAbortableLoad；错误只显示 code | 统一 loading/empty/error/403/404/conflict/read-only 状态 | P1 |
    50→| 旧版耦合 | WorkspaceFlow 直接 import LegacyRunPages；活动路由依赖 v2 client | v3 页面零 v2 页面/组件依赖 | P0 |
    51→| 可访问性 | 多数为原始 form/table/details | 标签、键盘、焦点、状态播报与表格语义 | P1 |
    52→
    53→### 6. 后端能力边界（不得用前端伪造）
    54→
    55→1. **跨工作区 All Runs 不存在**：只有 `/api/v3/workspaces/{t}/{p}/{w}/runs`。本方案的 All Runs 定义为“当前工作区内跨 Design”，不是跨租户聚合。
    56→2. **Run 列表无服务端搜索/筛选/排序/分页**：只有 `limit<=100`。方案在真实返回数据上做客户端筛选排序，并明确“最多 100 条”；不冒充全量历史。
    57→3. **Design 名称不在 LogicalRun 中**：通过同工作区 Designs API 以 `design_id` 关联；关联不到时显示 ID，不编造名称。
    58→4. **Submission Time / Duration 可用**：后端有 `created_at`、`finished_at`；前端类型需补全，Duration 由二者计算，运行中显示进行中。
    59→5. **Report 没有结构化 Testcase/Assertion API**：现有权威证据是 Manifest 中 simulation counts 与 `results.xml` 产物。方案展示真实计数并允许下载/读取 XML；无结构化断言明细时显示“未发布”，不得生成假列表。
    60→6. **Coverage/Wa
```

## [Q419] jsonl-line 1225  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="37e5ce14-8bc1-4141-9934-029eac2704f2" title="能力端点删除后的前端死契约清理接线清单">
波形查看器能力通道删除后的落地纪律（判定标准与理由以 IMMUTABLE 决策《删除服务端 GTKWave 打开端点，只保留下载》为准）：

1. **按钮可用性的接线位置**：凡依赖后端进程或环境的按钮，可用性只能由服务端探测决定，前端一律经 API 端点取值，不得在组件里硬编码功能入口。
2. **删干净而非置灰**：某条远程链路对真实用户无价值时，整条删除——端点 + 前端按钮 + 类型定义 + 白名单条目 + 安装脚本五处缺一不可；保留并加一句"如实提示"已试行一轮并判定为无效复杂度。
3. **死契约清理清单**：删除后必须同步清 `web/src/api/client.ts` 与 `web/src/types.ts` 中对应的调用函数、请求/响应类型与枚举成员，否则留下无使用者的死契约，后续改动会误以为该能力仍在。
4. **禁止实现的探测形态**：不得用"跳转自定义协议后失焦 / 超时"这类启发式冒充本机安装检测结果。

现状基线：`/v2/viewers`、`POST /v2/runs/{id}/waveform/open` 已于 2026-11-21 整体删除，波形卡片只保留 `Download dump`，当前项目不存在任何能力位探测通道。若要重新引入 GUI 端点，须先满足《GUI工具端点重新引入的安全闸门与白名单规范》的默认关闭闸门前提。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契
```

## [Q420] jsonl-line 1227  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_plan_created
content: Recall triggered by a newly created task plan; ignore if the current plan is unrelated to past experience

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="前端经 artifacts 端点取产物字节并显式绑定版本">
前端 web/src/api/client.ts 统一通过 /v2/runs/{id}/artifacts/{name}?version=N 获取预览和下载字节，不直连本地路径或 MinIO。服务端读取时校验 checksum，并返回 X-Artifact-Checksum / X-Artifact-Version 响应头。同一逻辑产物名可能对应 visible、hidden 或其他阶段的不同版本，取证与分享须显式绑定版本，不能把 latest 当成可复现引用。存储后端切换（local → minio+mysql）不要求页面改用对象存储地址；今后大文件传输优化应保留服务端鉴权和稳定的版本寻址。
</memory>
<memory id="4017b950-61ba-422c-9f65-f9b191c1b68a" title="阶段7设置中心：密文存储、提供方DB优先与令牌配额实现">
## Task description
- Core requirement: 在 chipdesign-agent feat/platform-overhaul 分支实现平台整改阶段 7「设置中心」：六分区设置页、主密钥加密落库与轮换、模型提供方数据库优先于 .env、端点 SSRF 防护、服务令牌配额与回收冷却、危险操作二次确认、鉴权关闭时服务端强制只读。
- Task background: 阶段 7 原始规格附件被系统临时目录清理，只剩摘要保留的八条要求；作用域/端点/表名等未逐字保留部分按仓库既有 v3 平台结构（EnterpriseContext + register_xxx_routes 分域模板 + platform_db 迁移清单）落定，假设记入 docs/decisions.md P21–P25。

## Execution process
1. app/settings/crypto.py：AES-256-GCM（依赖已有 pycryptodome 4.5.0，不新增依赖），主密钥仅来自 CDA_SECRET_KEY（32 字节 base64/hex），AAD 绑定 tenant/owner/key，对外只回显末四位掩码，有密文缺主密钥抛 ConfigurationError；单测 11 passed。
2. app/persistence/platform_db.py 追加 phase7_settings 迁移建 platform_settings（主键 tenant_id+owner+setting_key，value_json 与 secret_token 互斥，revision 递增）；app/settings/catalog.py 定义 14 个登记键（含 llm.max_calls_per_run、tokens.quota_per_user、tokens.recovery_minutes），未登记键与敏感标记由目录统一收口。
3. app/settings/store.py：get/list 永不返回明文，read() 才解密，rotate_secrets 先全量验证旧钥再单事务重封存；Action.MANAGE_SETTINGS → Role.TENANT_ADMIN 并加入 AUDITED_ACTIONS（加新动作必须同时补审计集合）。
4. app/api/v3/settings.py 提供 personal/admin 两组端点：personal 以 identity.principal.subject 为 owner、非成员 404；admin 读写均走 authorize 产生 allowed/denied 审计；AuthMode.NONE 时 GET 带 writable=false、写操作一律 403；装配期 SecretBox.from_env + ensure_key_ready() fail-closed。
5. app/persistence/platform_db.py 追加 phase7_llm_providers 迁移与 app/settings/providers.py ProviderStore：api_key 密文列、default 唯一、enabled 校验；resolve_llm_config 每次运行在 build_services 内解析（DB > env，热生效不需重启），CallBudgetLLM 超限抛 QuotaExceededError 且日志只记字符数/耗时/模型名。
6. app/security/llm_endpoint.py EndpointPolicy：https 必需（http 仅回环）、私网需 LLM_ALLOW_PRIVATE_ENDPOINTS 显式 opt-in、元数据/链路本地/组播恒拒、白名单、响应大小上限；HttpChatClient 发请求前重新 DNS 解析复核并用不跟随重定向的 opener。
7. app/settings/token_quota.py + MySQLServiceTokenStore.issue 增 quota_per_user/recovery_minutes：签发事务内 SELECT ... FOR UPDATE 统计活跃令牌（撤销后 recovery 分钟内仍计数），满则 QuotaExceededError；路由经 resolve_token_limits 读租户设置。
8. web/src/pages/SettingsPage.tsx 重写为六分区（连接/模型/后端/资源/令牌/审计入口），新增 SettingsPanel/ProvidersPanel 组件；破坏性操作（删除提供方、清除设置值）先 window.confirm，取消不发请求。
9. app/settings/rotate.py 轮换 CLI（CDA_SECRET_KEY 旧 + CDA_SECRET_KEY_NEW 新，main profile 需 --allow-production，只打印条数与 key_id），覆盖 settings 与 providers 两张表。

## Related files
- /app/settings/crypto.py
- /app/settings/catalog.py
- /app/settings/store.py
- /app/settings/providers.py
- /app/settings/token_quota.py
- /app/api/v3/settings.py
- /app/security/llm_endpoint.py
- /app/persistence/platform_db.py
- /web
```

## [Q422] jsonl-line 1230  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="b1eaf0a0-5417-4daa-bb90-72d6962d7567" title="RTL 只读视图用 monaco-editor 本地装配而非 CDN 编辑器组件">
结论：`web/src/components/RtlViewer.tsx` 的 RTL 只读视图改用 `monaco-editor` 的 `editor.api` + Vite `?worker` 在本仓库内装配（`web/src/lib/monacoEnv.ts`），SystemVerilog 的 Monarch 语法与深浅两套主题自行注册（`web/src/lib/svLanguage.ts`），不使用 `@monaco-editor/react`。

理由：`@monaco-editor/react` 默认从 jsdelivr 拉取 Monaco，离线或内网环境直接不可用，还会把第三方 CDN 变成运行时依赖；而 `editor.main` 会整包加载内建语言服务，体积不可控。

被否决方案：CDN loader（离线失效）；自研 `<pre>` + 行号视图（无装饰、无行定位能力）；直接引 `editor.main`（体积过大）。

适用与失效条件：仅在进入 RTL 页签时 `lazy()` 加载，独立 chunk 约 2.7 MB / gzip 694 kB，主包不受污染；jsdom（`MODE === "test"`）与加载失败时回退纯文本行号视图，行号语义保持一致。若将来引入内网自建 CDN 或按需裁剪的 Monaco 发行版，可重新评估。
</memory>
<memory id="e35334e8-3827-4f12-810d-97287aef6bc4" title="monaco-editor 0.57 子路径不能带 esm/vs 前缀">
Bug 类别：TypeScript 报 `TS2307 Cannot find module 'monaco-editor/esm/vs/editor/editor.api'`。

根因：`monaco-editor` 0.57 的 `package.json` exports 为 `"./*": "./esm/vs/*.js"`，再写 `esm/vs/` 前缀会被解析成 `esm/vs/esm/vs/...`。

修复模式：import 写成 `monaco-editor/editor/editor.api`，worker 写成 `monaco-editor/editor/editor.worker?worker`。

可复用教训：带 exports map 的包升级后，先读 `node_modules/<pkg>/package.json` 的 exports 再决定 import 路径，不要照抄旧版或文档里的深层路径；这类错误表现为类型解析失败而不是运行时失败，`vite build` 可能仍能通过，必须以 `tsc` 结果为准。
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="4ab33d69-a1f7-400c-84f5-06a83425aa26" title="前端npm脚本与Makefile集成">
前端工程通过 npm scripts 管理（dev/build/typecheck/test），并在根目录 Makefile 中集成 web-install/web-dev/web-build/web-typecheck/web-test 目标，这些目标不进入 verify 流程且不依赖 Python venv。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q423] jsonl-line 1233  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="178bb148-32b0-4e33-aa23-4e9e2b8e1f13" title="前端依赖声明与 EBADENGINE 非阻塞告警约束">
前端 web/ 目录的依赖管理专项约束（完整技术选型见「芯片设计Agent前端与后端技术栈」，此处不复述）：

1. 新增依赖须走 web/package.json 正式声明，禁止临时 CDN 引入；改动后仍按 typecheck / test / build 三项收口。
2. @xyflow/react（React Flow）虽已安装在 package.json，但全仓零 import、从未接线；RTL Canvas 块图渲染最终走自研 Canvas 2D 方案（用户明确否决 React Flow 与 SVG 绘块线），不要依据本记忆判断"电路图用 xyflow 渲染"。该遗留依赖标记为待移除，但不得未经确认改动 package.json / lock 文件。
3. 依赖安装会触发 EBADENGINE 警告（要求 node ^22.22.2 || ^24.15.0 || >=26.0.0，当前 v24.13.0），属非阻塞告警，不影响构建与测试。
</memory>
<memory id="aa251844-4e2c-4ec0-922e-c7ee0a980e81" title="保持Web形态而非桌面壳的决策与外部工具桥接方案">
结论：chipdesign-agent 保持 FastAPI + Web 前端形态，不为"能用 GTKWave"改造成 Electron/Tauri 桌面壳；外部工具能力抽成 ExternalToolBridge 接口（web 实现=下载 artifact + 提示外部打开；将来桌面实现=spawn 本地进程），Web 与桌面共用同一套 React 业务代码。

理由与权衡：
- GTKWave 是 GTK3 桌面程序，任何壳（Chromium 或系统 WebView）都只能 spawn 独立窗口，无法嵌入；XEmbed reparent 在 Wayland/WSLg 下不可靠。因此"换壳才能用 GTKWave"的前提不成立，两种形态的实际差别只有"由谁启动它"，一条 bridge 即可覆盖。
- 四联动（代码行号 / 电路图高亮 / 波形时间点 / 修复前后 diff）缺的是锚点数据而非原生能力：DebugContext 刻意把 RTL 引用脱敏为 alias="rtl.sv"、patches.py 的 Hunk(search, replace) 不含行号、FailureWindow 只有 cycle 序号且 WaveformRef 禁止从周期伪造真实时间。换壳不会让任一项变简单。
- 桌面壳若在本机跑 Verilator/Yosys，等于把执行链降级为 isolation: none，与现有 Docker 隔离 fail-closed 红线冲突，取证链、COMPAT 探测与 make verify 门禁都要重做；而 Windows 本机没有 EDA 工具链，最终仍需调 WSL/容器。
- 纯网页无法识别用户本机是否安装 GTKWave：浏览器没有枚举已安装程序的 API，也查不到自定义协议是否有处理器；"跳转后失焦/超时"只是启发式，不能作为"未安装"证据。因此 web 形态下只能如实说明"浏览器看不到你电脑上装了什么"并提供 Download dump；真正要"点击即判定本机未安装"，只有本机助手（127.0.0.1 health 探测，唯一可靠）或桌面壳两条路，且都要求用户额外安装组件。

被否方案及为何仍属合理：Tauri 桌面壳（包体小、能 spawn 进程读本地文件）、VSCode 扩展（宿主自带 Monaco/终端/diff/file:line 跳转，开发量最小）——两者都是可行的分发或产品形态，只是不应作为当前功能的前置重构。Questa 无许可证只探测并报 LICENSE_UNAVAILABLE；GTKWave 保留为下载后外部打开兜底；FST 虽 simulation.mk 支持 --trace-fst 但 v2 trace_format 契约仅 vcd|none，放开需单独一轮。

适用与失效条件：适用于后端继续服务端执行 + Docker 隔离的当前架构。若未来确定要离线单机交付、或产品定位变为 IDE 插件，则本决策应重新评估；一旦引入本机执行，必须先解决 isolation 标记与取证链问题。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q426] jsonl-line 1241  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Notes
- 本条中"侧栏 Canvas 指向 /workspaces"的导航状态已作废：后续会话已把 Canvas 恢复为 v2 RTL 画布 /canvas，随后又将侧栏重构为 WORKSPACE(v3) 分组（Designs/Canvas/Runs/Results）+ LEGACY CONSOLE(V2) 分组，Canvas 解析到最近打开的 v3 设计画布。以《图生RTL候选与v3主入口收口及隔离统一实例验收》为准。
- SidebarNav 的 items/href 断言集中在 SidebarNav.test.tsx 与 App.test.tsx，改导航必须同步这两处，否则会出现"实现已改、测试仍锁旧语义"的红测。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2.
```

## [Q428] jsonl-line 1246  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="4017b950-61ba-422c-9f65-f9b191c1b68a" title="阶段7设置中心：密文存储、提供方DB优先与令牌配额实现">
## Task description
- Core requirement: 在 chipdesign-agent feat/platform-overhaul 分支实现平台整改阶段 7「设置中心」：六分区设置页、主密钥加密落库与轮换、模型提供方数据库优先于 .env、端点 SSRF 防护、服务令牌配额与回收冷却、危险操作二次确认、鉴权关闭时服务端强制只读。
- Task background: 阶段 7 原始规格附件被系统临时目录清理，只剩摘要保留的八条要求；作用域/端点/表名等未逐字保留部分按仓库既有 v3 平台结构（EnterpriseContext + register_xxx_routes 分域模板 + platform_db 迁移清单）落定，假设记入 docs/decisions.md P21–P25。

## Execution process
1. app/settings/crypto.py：AES-256-GCM（依赖已有 pycryptodome 4.5.0，不新增依赖），主密钥仅来自 CDA_SECRET_KEY（32 字节 base64/hex），AAD 绑定 tenant/owner/key，对外只回显末四位掩码，有密文缺主密钥抛 ConfigurationError；单测 11 passed。
2. app/persistence/platform_db.py 追加 phase7_settings 迁移建 platform_settings（主键 tenant_id+owner+setting_key，value_json 与 secret_token 互斥，revision 递增）；app/settings/catalog.py 定义 14 个登记键（含 llm.max_calls_per_run、tokens.quota_per_user、tokens.recovery_minutes），未登记键与敏感标记由目录统一收口。
3. app/settings/store.py：get/list 永不返回明文，read() 才解密，rotate_secrets 先全量验证旧钥再单事务重封存；Action.MANAGE_SETTINGS → Role.TENANT_ADMIN 并加入 AUDITED_ACTIONS（加新动作必须同时补审计集合）。
4. app/api/v3/settings.py 提供 personal/admin 两组端点：personal 以 identity.principal.subject 为 owner、非成员 404；admin 读写均走 authorize 产生 allowed/denied 审计；AuthMode.NONE 时 GET 带 writable=false、写操作一律 403；装配期 SecretBox.from_env + ensure_key_ready() fail-closed。
5. app/persistence/platform_db.py 追加 phase7_llm_providers 迁移与 app/settings/providers.py ProviderStore：api_key 密文列、default 唯一、enabled 校验；resolve_llm_config 每次运行在 build_services 内解析（DB > env，热生效不需重启），CallBudgetLLM 超限抛 QuotaExceededError 且日志只记字符数/耗时/模型名。
6. app/security/llm_endpoint.py EndpointPolicy：https 必需（http 仅回环）、私网需 LLM_ALLOW_PRIVATE_ENDPOINTS 显式 opt-in、元数据/链路本地/组播恒拒、白名单、响应大小上限；HttpChatClient 发请求前重新 DNS 解析复核并用不跟随重定向的 opener。
7. app/settings/token_quota.py + MySQLServiceTokenStore.issue 增 quota_per_user/recovery_minutes：签发事务内 SELECT ... FOR UPDATE 统计活跃令牌（撤销后 recovery 分钟内仍计数），满则 QuotaExceededError；路由经 resolve_token_limits 读租户设置。
8. web/src/pages/SettingsPage.tsx 重写为六分区（连接/模型/后端/资源/令牌/审计入口），新增 SettingsPanel/ProvidersPanel 组件；破坏性操作（删除提供方、清除设置值）先 window.confirm，取消不发请求。
9. app/settings/rotate.py 轮换 CLI（CDA_SECRET_KEY 旧 + CDA_SECRET_KEY_NEW 新，main profile 需 --allow-production，只打印条数与 key_id），覆盖 settings 与 providers 两张表。

## Related files
- /app/settings/crypto.py
- /app/settings/catalog.py
- /app/settings/store.py
- /app/settings/providers.py
- /app/settings/token_quota.py
- /app/api/v3/settings.py
- /app/security/llm_endpoint.py
- /app/persistence/platform_db.py
- /web/src/pages/SettingsPage.tsx
- /docs/decisions.md

## Notes
- 集成测试首跑失败：租户前缀拼出 26 字符超 SCOPE_ID_PATTERN 上限 24，须复用既有短前缀约定；InvalidRequestError 在项目里映射 422 而非 400，断言前先查 errors.py 的 http_status。
- WSL python 无法打开 Windows 绝对路径 c:\...，脚本内路径须写成 /mnt/c/...；PowerShell 重定向 git log 中文输出会乱码，用 wsl 侧 xxd 验证提交信息字节才是 UTF-8。
- 新写文件默认落成 CRLF，Python 源码需归一为 LF（PROGRESS.md 保持 CRLF），git ls-files --eol 区分索引与工作区换行避免整文件重写噪声。
- 规格附件丢失时不得假装按原文验收：把假设显式记入 decisions.md 并在汇报中标注哪些是推断。

## Task overview
completed：阶段 7 全部八个要求落地。证据——后端全量 pytest tests/unit -q -W error → 1627 passed in 1001.04s；MySQL 集成（CDA_STORAGE_IT=1）settings/providers/quota 三套共 16 passed；前端 npm run typecheck 通过、vitest 574 passed (65 files)、build 成功；uv tool run --offline ruff check All checks passed。真实启动 test profile + CDA_AUTH_MODE=none：/api/v3/health 200，personal/admin/providers GET 均 writable=false，PUT 一律 403 mode=none。边界：浏览器截图回归需真实部署未做；phase7_* 迁移只对 test profile 执行，main 待部署方显式 db-i
```

## [Q437] jsonl-line 1278  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8014b7d1-91e4-4691-98b8-8625c40fc010" title="重启uvicorn用ss端口反查pid替代pkill -f关键字匹配">
重启 chipdesign-agent 的 uvicorn 服务时，若用 `pkill -f 'workflow_v2.py serve'`，该模式会同时匹配到正在执行这条 pkill 的 shell 自身 cmdline（其命令行也含此字符串），结果把自己连同后续命令一起杀掉，表现为命令静默无输出、退出码非 0、服务实际没起来。

正确做法（两步）：
1. `ss -ltnp | grep <端口>` 拿到监听该端口的真实 pid（以端口为准，不以命令关键字为准）；
2. `kill <pid>` 精确终止后再重新起服务。

排查同类现象的判据：只要"停进程命令返回空输出 + 退出码非 0 + 服务状态未变"三者同时出现，优先怀疑是关键字自匹配误杀而非目标进程不存在；核实存活一律改用落盘的 ps/ss 输出，不要靠再次 pkill 探测。
</memory>
<memory id="82bf172e-b8db-41fc-aeb5-f31809a02890" title="受管容器执行不得依赖宿主超时与自动删除来收口">
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove ordering and fencing-conditioned write-back. Applies to chipdesign-agent 的 v3 受管执行链（app/sandbox、app/scheduling、app/runtime/whitelist.py）；不适用于纯 local 后端一次性子进程执行与 tests/integration 下的历史 docker run 断言口径。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源
```

## [Q442] jsonl-line 1286  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不
```

## [Q443] jsonl-line 1287  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表
```

## [Q444] jsonl-line 1289  (命中: Lease, Canvas)
```text
<system-reminder>
The current system time is Thursday, December 3, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
我的最终目标是一次性建设完整的生产级 RTL Verification IDE，而不是先做一个简化版本。

1. 采用双画布架构：
   - RTL Structure Canvas：负责 Block、Port、Net、Register、Counter、Memory、Logic 等 RTL 结构设计，以及 RTL 代码生成和 Revision 管理。
   - Verification Workflow Canvas：属于 Task，负责 Lint、Simulation、Formal、Coverage、Mutation、Synthesis、Agent Debug、RTL Patch 和 Re-verification 等工作流的配置与执行。
   - 两个 Canvas 共享 Design、Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。

2. 本轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限。先审计现有前后端，再补齐必要的后端契约和前端功能。

3. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界和安全机制，不允许为了快速开发而简化。

4. 必须完成完整业务闭环：
   RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report。

5. Synopsys、Cadence、Siemens EDA 等商业工具通过 Remote EDA Provider 和后端 Adapter 扩展接入，不允许浏览器直接调用商业 EDA。

6. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能。

7. 请先输出完整的前后端差距审计、数据库变更计划、API 契约、页面迁移方案和实施顺序，然后按照完整目标执行。所有阶段都必须有自动化测试和集成验收。

分阶段是工程实施顺序，不代表最终功能可以延期或删减。最终验收必须覆盖双画布及完整 RTL 验证闭环。
</user_query>
```

## [Q445] jsonl-line 1291  (命中: 不动, Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`），导出 `register_xxx_routes(app, *, database: PlatformDatabase)`，在 `create_v3_app` 末尾依次调用注册；模块内自带 `_scope_id` / `_resolve_workspace` / `_authorize` 等本地辅助，不复用 app.py 私有函数以避免循环导入。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。
4. 平台表：DDL 全部集中在 `app/persistence/platform_db.py` 的建表清单，由 `ensure_schema()` 每次启动以 IF NOT EXISTS 幂等补齐；加列要同步写入方与读取方，且长度必须容纳真实取值（实例教训：scheduler lease holder 曾拼 `worker@host` 超 VARCHAR(64)，改为只用 worker_id）。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed，不静默提供未鉴权兼容层。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session 而非读 cookie，因 cda_csrf 的 path 限定 /api/v3 页面脚本读不到），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Note
```

## [Q446] jsonl-line 1293  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda容器内工具链路径与Python依赖实测">
chipdesign-agent 的 EDA 容器**内部**运行环境实测事实（2026-11-20，镜像来源与演进链以《Docker 沙箱隔离实现清单与 cda-eda 镜像演进链》为准）：

- 当前生效镜像 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…）。
- 容器内工具链全部位于 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`——镜像内 `/opt` 只有 `eda` 一个子目录。
- 容器内 Python 必须自带 pydantic 才能导入 app 侧模块；6.9 已装齐与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 的表现是容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，而仿真结果被记为 ERROR / SIMULATION_RESULT_INVALID，不会直接暴露成依赖错误。
- 镜像只存在于宿主侧 Docker 引擎：容器内部既无 docker CLI 也无 daemon，无法从容器内再套一层容器或查询镜像列表。
- 宿主侧仍是双解释器：pytest/工具层用 `~/.venvs/cda/bin/python`，仿真所需 cocotb 在 `~/.local/eda`（micromamba）环境；宿主 PATH 有 g++，故同一份 CXX 回退配方两侧通用。
- 触发形态：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 <venv python> scripts/run_ladder.py --design <d> --seed 20261112 --repeats 3`；不加 `--trusted` 即走 fail-closed，引擎或镜像不可用时返回 ISOLATION_UNAVAILABLE 而不降级为宿主执行。
- commit 派生新镜像时必须用 `--change` 复位 User=1000:1000、Cmd=["/bin/bash"]、WorkDir=/work 三项配置基线，否则继承临时容器的 root 用户与 pip 命令。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正
```

## [Q448] jsonl-line 1298  (命中: 不动, Lease, Canvas)
```text
<attached_files>

<code_selection path="C:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\完整双画布_RTL_Verification_IDE_feeb287c.md" lines="1-300">
     1→# 完整双画布 RTL Verification IDE：差距审计与实施方案
     2→
     3→## 1. 目标、范围与当前结论
     4→
     5→最终闭环：`Project → Design → RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report`。补充闭环：`失败证据 → Agent Debug → Patch Proposal → 人工批准 → 新 Revision / Plan → 子 Run Re-verification → 对比报告`。
     6→
     7→本方案覆盖两份完整规格和用户最新七项要求；规格中“后端支持时”的条件不是本轮功能上限，缺失后端一并实现。阶段仅代表工程依赖，不是 MVP、不代表高级功能延期。旧《v3 产品化前端重构》计划保持完成状态且不修改，其历史测试不能证明本方案已完成。
     8→
     9→保留 React、TypeScript、Vite、React Router、本地 Monaco、自研 RTL Canvas；不为页面迁移重建技术栈。保留 FastAPI、Pydantic、LangGraph、MySQL、MinIO、独立 Worker，以及 Job/Attempt/隔离/Lease/Heartbeat/Fencing/outbox。商业工具只能由后端 Adapter 访问，浏览器不接触 EDA Endpoint、许可证或执行凭据。
    10→
    11→本次结论来自源码、两份规格及 Git 历史核对。当前是方案交付，不是产品验收通过；本轮尚未重新执行编译、测试、浏览器或 EDA 验收。旧工作区存在大量未提交修改和删除，实施只修改明确范围，不回滚或覆盖他人工作。
    12→
    13→## 2. 前后端差距审计
    14→
    15→状态含义：已有＝发现实现，不等于本轮已验证；部分＝仍有影响完整闭环的缺口；缺失＝没有满足目标的产品路径；待实测＝代码或配置存在，外部环境尚无本轮证据。
    16→
    17→| 领域 | 当前事实与源码依据 | 必须补齐的能力 | 验收阶段 |
    18→|---|---|---|---|
    19→| 项目及设计资产 | 已有 scope、项目/权限基础、Design 创建与列表；`WorkspaceFlow.tsx` 主入口仍偏简单列表/表单 | Project 描述、成员、活动、统计、编辑/归档；Design 分类、模板/空白/导入、搜索筛选、Overview、Files 和七页面上下文 | P1/P2 |
    20→| RTL Structure Canvas | `web/src/lib/blockdiagram/` 与 `components/blockdiagram/` 已有引擎、IO/Register/Mux/FIFO/ALU/Logic/Counter/Memory、布局和交互 | 保留既有能力，补统一 Block/Port/Net 模型、层级、诊断定位、可靠生成/源码同步、版本归属；不能用表单替换画布 | P1/P2 |
    21→| 历史 Canvas 能力 | Git 中有 Diff/Proposal/Trajectory/Anchor/SemanticTree/Issue 等组件及测试；部分在工作区被旧阶段删除或未接入 | 按行为迁移到当前业务模型，补回等价测试；不恢复 V2 Console/API plumbing，不盲目还原删除文件 | P2/P5/P6 |
    22→| 草稿存储 | `app/design/models.py` schema 3 内含文件 text 与宽泛 diagram；正文在 MySQL JSON | 源码与图正文落 MinIO，MySQL 保存元数据与 ArtifactRef；源码/结构草稿独立 CAS 和历史 | P1 |
    23→| Revision | `DesignSnapshotIdentity` schema 1 固定文件/配置，但 diagram 不进入 immutable identity | 新版本 identity 固定结构图、生成映射、约束/验证资产引用；旧 hash 不变；双草稿原子校验提交 | P1 |
    24→| 恢复与 Diff | 基础 `/restore` 已支持恢复 Draft；当前 `RevisionHistory.tsx` 与 `workspace.ts` 实际走 `/restore-commit`；Diff 偏输入 JSON | 主产品统一先恢复 Draft、再显式 Commit；保留安全兼容接口；Monaco 文件 Diff＋结构 Diff＋配置 Diff | P1/P2 |
    25→| Task/Plan | `verification_tasks.py` 已有 CRUD、归档、CAS、不可变 Plan；Plan 仅 profile/resources/top；Task 未绑定默认 Revision | 明确 Task Revision binding、独立工作流草稿/版本、完整 Plan、Simulator Profile、重复验证与对比 | P3 |
    26→| Verification Workflow Canvas | `workflow/unified/models.py` 有确定性 DAG，`profiles.py` 仅固定批准目录；没有 Task 编辑画布 | 独立节点/边/状态/API/存储、schema-driven Inspector、校验/发布、失败分支、运行态叠层与控制台 | P3/P4/P5 |
    27→| Verify 输入 | 新 Run 要 Revision，但 Task/Plan 两项可同时为空；直接 Job/兼容入口可能绕开完整业务绑定 | 所有新产品执行固定 Task/Plan/Revision/Workflow/Profile/Provider/测试资源/批准配方；提交预检与幂等 | P3/P4 |
    28→| 高级 EDA | 有真实工具封装，但 `unified_publication.py` 对高级阶段和 FIFO/profile 有硬限制 | 通用多文件 RTL＋独立验证包、Lint/Simulation/Formal/Coverage/Mutation/Synthesis/Netlist 等完整执行与证据合同 | P4 |
    29→| Simulator Profiles | `app/tools/eda/profiles.py` 是后端静态配方；设置页面实际主要展示 Workflow Profiles/Registry | 持久化 CRUD、版本、默认、启停、能力/资源校验；区分 Workflow、Simulator 配置与 Provider | P3 |
    30→| Remote EDA | Registry/安全 Gateway 有基础；`mcp_backend.py` 只有同步 XML 仿真桥，不支持完整远程 Job 生命周期；TTL 健康不等于主动探测 | 真实 Test Connection、发现能力、submit/query/cancel/logs/collect/recover、幂等对账、商业 Adapter 和 typed receipt | P4 |
    31→| 发布安全 | 本地租约、fence、staging、Manifest 已有；发布强制 `container_execution_id` | 保留本地校验；增加真正的 remote execution 身份，不伪造容器 ID；迟到/失租/取消竞争一律挡在发布门外 | P4 |
    32→| Run/All Runs | 已有 Run/Stage/Job/Attempt、取消/重试和 Manifest；列表最多 100 条，过滤分页不足 | 服务端游标搜索、阶段明细、日志游标、统一 SSE、输入快照、父子执行与可比性规则 | P4/P6 |
    33→| Agent/Patch | 已有 LangGraph/Agent 及部分历史 UI，未形成新 Task/DAG 下完整修复闭环 | Structured Output、有限重试/预算、证据引用、Patch 审批、测试 checksum 保护、独立新 Revision/子 Run | P5 |
    34→| Report/Waveform | `ReportView.tsx` 已有 pinned Manifest、Attempts/日志、XML、VCD、SVG 和 checksum 检查 | 结构化 testcase/assertion、Coverage/Mutation/Formal/Synthesis 分析、分页/大波形索引、报告导出和多 Run 对比 | P6 |
    
```

## [Q449] jsonl-line 1300  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_plan_created
content: Recall triggered by a newly created task plan; ignore if the current plan is unrelated to past experience

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端改动的执行验证与被禁止执行时的静态核查策略">
## Goal
在 chipdesign-agent 提交代码变更前确定验证方式：默认走执行验证；当阶段禁止运行测试/编译/lint/探测时，用只读手段替代并留痕未验证风险。

## Steps
Step 1: 常规路径 — 依次运行 `npm run typecheck`、`npm test`、`npm run build`，三项全绿方可视为完成
Step 2: 零执行替代 — read_file 回读被适配模块锁定精确签名（构造参数名、返回字段、异常类型、枚举取值），再 grep 每个新引用符号到定义处逐字比对，形成签名对照表
Step 3: 按单向依赖顺序落地 — 契约层 → 适配层 → 编排层 → 前端接线 → 测试定义 → 文档；每层收口确认本层引用符号在上层真实存在且拼写一致
Step 4: 定向静态扫描 — grep 新改文件查未使用导入、同一标识符的第二种调用形态、被删逻辑残留、只在失败时抛异常的判断写法，并用行宽正则替代不可用的 lint；命中处所在函数完整重读再裁决
Step 5: 留痕汇报 — 按批追加"新增/修改文件 + 设计要点 + 已知边界 + 验证未运行"，显式声明零执行并逐条列出待实测风险

## Notes
- 凭记忆写接口签名 causes 适配层大面积参数对不上，动手前必须完整回读被适配模块而非只看摘要
- 底层不提供某能力时放宽判定或写占位空实现 causes 语义污染，必须显式拒绝并用扩展字段保留精确语义
- 汇报不区分"实现完毕"与"验证通过" causes 下游把未跑代码当既有能力复用，必须显式声明零执行
- 未纳入类型检查包含范围的测试文件报错当真实缺陷 causes 无谓改动，先确认工具诊断范围再决定是否修
</memory>
<memory id="3a38fac5-068f-4e2e-bf40-090f4225e466" title="RunWorkspace 唯一落盘根与 SBY 原生状态只读">
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`；任何新 EDA 工具接入都不得再往 `examples/<design>/sim_build` 或 `examples/<design>/out/coverage-*` 直接写，否则重新引入 replay 与 verify 并发互相污染的缺陷。构建缓存键由 trace / coverage / 隔离模式 / 工具版本四要素组成并落成 `build-key.json`（位于该 build 目录内），覆盖率报告解析从该键回查工具版本而不是重新探测环境。
   - 与沙箱挂载布局的关系：沙箱侧文档中的 `<example>/sim_build`、`<example>/out` 两个可写子挂载是 **H1 之前的历史布局**（Phase 6.5 逃逸测试当时的证据口径）；H1 之后宿主侧产物一律落 scratch/<run_id>，`isolation.py` 的 `sandbox_mount_plan` 随 workspace 走。**可写子挂载的实际取值以调用方传入的 `with_mounts(...)` 入参为准，不是固定层级**：仿真侧传工作区内的 build 目录，而 `app/tools/eda/coverage.py` 传的是整个 run_dir（`CoverageRun.isolation["mounts"]["writable"] == [str(run_dir)]`，仓库根以 read_only=True 挂载）。写测试断言时必须回读调用点，不要照抄旧路径也不要臆测成 build 子目录。改挂载布局时同样以 `sandbox_mount_plan` 的实际入参为准。
2. 形式化结论的唯一来源是 SBY 自己生成的状态与引擎日志：`app/tools/eda/sby.py` 的 status 只做只读解析，文件缺失一律拒绝而不推断、不补造。`app/tools/eda/formal_environment.py` 只提供候选工具组合的显式登记，不代表组合已锁定。SVA 一律用 bind 文件挂接（`examples/<design>/formal/*_sva.sv`），禁止改写被测 RTL 主体。
3. 失败上下文采集点固定在"执行之后、解析 results.xml 之前"（`failure_context.json` 落在 `results_path.parent`），窗口为最近 32 次采样；缺窗口不补造。公开调试上下文 `app/agent/context/debug_context.py` 只能承载中性引用（checksum、版本别名、结构化 ref），bug 名与隐藏测试内容必须在构造阶段就被排除，事后过滤不可靠。

工具类逻辑统一放 `scratch/tools/`，禁止写入 out/ 等证据目录；清理入口 `make clean-scratch` 默认 dry-run + 白名单。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q451] jsonl-line 1303  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="0a7e66dd-5953-4ae5-ae66-27d214faa6ca" title="make verify 门禁仅判安全不变量 fix_rate 只报告">
Conclusion: 自动化门禁（make verify 的沙箱/基准 gate）只判定确定性与安全边界——补丁校验、canary 不泄露、接口契约、失败分类规则、测试文件与 Reference Model 的 checksum 不变、整模块重写不得被判成功、隐藏测试过拟合不得判成功；模型修复率（fix_rate）、平均轮数、edit_ratio、token 消耗等指标只如实报告，不作为红/绿判据。

Rationale (trade-off): 修复率取决于当次模型与采样设置，把它设成门槛会让 CI 因外部能力波动而永久变红，进而诱导执行者放宽阈值或改测试来"变绿"，这正是可信度加固要消除的行为；而安全边界类断言是可复现、可归因的，适合做门禁。代价是"模型没修好"不会自动阻断合入，需要靠报告与文档显式承接。

Rejected alternatives: (1) 以 fix_rate/全样本 ok=true 作为硬门禁——同样合理且更严格，但会把不可控的模型质量转成 CI 抖动，实测在单个样本两轮被 edit_ratio 阈值拒绝时就会整体变红；(2) 把基准脚本的非零退出码直接当作门禁失败——被拒，因为该退出码混合了"质量未达标"和"红线违规"两种语义，需拆开分别判定。

Applicable / expiry conditions: 在被测对象是外部模型输出质量、且存在明确的确定性安全不变量可分离时成立；一旦修复率被纳入验收合同（例如切换为固定权重模型或引入回归基线），或安全不变量本身可被形式化验证覆盖，则应重新评估是否让质量指标进门禁。基础设施类失败（如容器引擎掉线导致的用例变红）不属于任一侧，必须单独记为阻塞项而不是放宽门禁。

## Notes
- 2026-11-19 新增：`REWRITE_SUSPECTED` 闸门取代 `EDIT_RATIO_EXCEEDED`，对尺寸类拒绝只记录不阻断；`soft_over_30pct` 等软指标字段加入结果元数据。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时
```

## [Q453] jsonl-line 1309  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="前端经 artifacts 端点取产物字节并显式绑定版本">
前端 web/src/api/client.ts 统一通过 /v2/runs/{id}/artifacts/{name}?version=N 获取预览和下载字节，不直连本地路径或 MinIO。服务端读取时校验 checksum，并返回 X-Artifact-Checksum / X-Artifact-Version 响应头。同一逻辑产物名可能对应 visible、hidden 或其他阶段的不同版本，取证与分享须显式绑定版本，不能把 latest 当成可复现引用。存储后端切换（local → minio+mysql）不要求页面改用对象存储地址；今后大文件传输优化应保留服务端鉴权和稳定的版本寻址。
</memory>
<memory id="7f9d7e17-d83a-4561-ade5-8871441d43ce" title="统一执行链接通选择一次性隔离实例而非放宽隔离守卫">
Conclusion: 接通 v3 统一执行链（Runs/Results）时选择"另起一次性隔离实例"而非修改隔离守卫复用实时库；同时把前端主入口切到 v3 流程、v2 控制台降级为 Legacy 分组而不是删除。

Rationale (trade-off): 隔离守卫要求平台库本身是一次性 scratch 命名且同名桶，改造实时库等于把用户已有的历史 Run、设计、会话整体迁空，且该类库不提供重置、DDL 应用后不可回滚；而新起实例只多花装配成本、零数据风险，代价是它不是用户日常那个控制台。侧栏同理：删旧入口会切断仍在使用 v2 的链路，保留并降级信息量损失最小。

Rejected alternatives: ①改 unified_backup/db_profiles 守卫让统一链接受实时 test 库——被否，因动的是专门划出的安全隔离边界且不可逆；②在 v2 老画布内直接接图生 RTL 并跳 new run——被否，因 v2 无 draft/revision 概念，生成结果无法存草稿或 diff，会长期并存两套界面；③保持 overview 为空间首页——被否，因该页依赖统一链，未装配时首屏即报错。

Applicable / expiry conditions: 在"演练证据必须与实时数据物理隔离"这一前提成立期间有效；若未来出现合规的统一 scratch 环境、或用户明确接受在实时库上启用统一链并放弃该项隔离，则需重新评估。验证脚本选取"最新一次运行目录"必须按 mtime 而非名称排序——本轮按名称排序曾把通过证据写进已废弃实例目录，导致取证贴错标签并被迫重跑。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q454] jsonl-line 1312  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q455] jsonl-line 1313  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q456] jsonl-line 1317  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q458] jsonl-line 1321  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Maintainer/Admin）；4. 优化运行列表与详情页，支持服务端筛选、配置复用、回归基线比较及大文件流式预览。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQ
```

## [Q464] jsonl-line 1487  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不再消耗凭据
```

## [Q466] jsonl-line 1529  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q468] jsonl-line 1543  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q472] jsonl-line 1588  (命中: Sandbox, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规
```

## [Q478] jsonl-line 1674  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Notes
- 本条中"侧栏 Canvas 指向 /workspaces"的导航状态已作废：后续会话已把 Canvas 恢复为 v2 RTL 画布 /canvas，随后又将侧栏重构为 WORKSPACE(v3) 分组（Designs/Canvas/Runs/Results）+ LEGACY CONSOLE(V2) 分组，Canvas 解析到最近打开的 v3 设计画布。以《图生RTL候选与v3主入口收口及隔离统一实例验收》为准。
- SidebarNav 的 items/href 断言集中在 SidebarNav.test.tsx 与 App.test.tsx，改导航必须同步这两处，否则会出现"实现已改、测试仍锁旧语义"的红测。
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端改动的执行验证与被禁止执行时的静态核查策略">
## Goal
在 chipdesign-agent 提交代码变更前确定验证方式：默认走执行验证；当阶段禁止运行测试/编译/lint/探测时，用只读手段替代并留痕未验证风险。

## Steps
Step 1: 常规路径 — 依次运行 `npm run typecheck`、`npm test`、`npm run build`，三项全绿方可视为完成
Step 2: 零执行替代 — read_file 回读被适配模块锁定精确签名（构造参数名、返回字段、异常类型、枚举取值），再 grep 每个新引用符号到定义处逐字比对，形成签名对照表
Step 3: 按单向依赖顺序落地 — 契约层 → 适配层 → 编排层 → 前端接线 → 测试定义 → 文档；每层收口确认本层引用符号在上层真实存在且拼写一致
Step 4: 定向静态扫描 — grep 新改文件查未使用导入、同一标识符的第二种调用形态、被删逻辑残留、只在失败时抛异常的判断写法，并用行宽正则替代不可用的 lint；命中处所在函数完整重读再裁决
Step 5: 留痕汇报 — 按批追加"新增/修改文件 + 设计要点 + 已知边界 + 验证未运行"，显式声明零执行并逐条列出待实测风险

## Notes
- 凭记忆写接口签名 causes 适配层大面积参数对不上，动手前必须完整回读被适配模块而非只看摘要
- 底层不提供某能力时放宽判定或写占位空实现 causes 语义污染，必须显式拒绝并用扩展字段保留精确语义
- 汇报不区分"实现完毕"与"验证通过" causes 下游把未跑代码当既有能力复用，必须显式声明零执行
- 未纳入类型检查包含范围的测试文件报错当真实缺陷 causes 无谓改动，先确认工具诊断范围再决定是否修
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一
```

## [Q481] jsonl-line 1695  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 ap
```

## [Q482] jsonl-line 1698  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="8704e3be-3f12-4fc2-ab33-afbac0f1f399" title="前端 web 目录的 Node 工具链位置与调用约束">
chipdesign-agent 的前端（web/）工具链在 **Windows 侧**可用：node v24.13.0、npm 11.6.2、registry https://registry.npmjs.org/；WSL Ubuntu 内没有独立可用的 node（PATH 里 /mnt/c/Program Files/nodejs 因空格与括号在 bash 不可靠），npm 命令一律在 PowerShell 侧执行，不要走 `wsl bash -lc`。

调用方式（分场景，本轮实测校准）：
- 常规脚本（dev/test/build/typecheck）：在 web/ 目录直接 `npm run <script>` 即可正常工作（如 `npm run typecheck`、`npm test -- --run`、`npm run build`）。
- 依赖安装（install）仍需把缓存指到工作区内，否则可能静默失败：`node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" install --no-audit --no-fund --cache .\.npm-cache`。
- 同一条命令里带管道重定向（| Out-File / | Tee-Object）有时会让 node.exe 启动被拒，遇到时去掉管道、事后读日志文件。
- 沙箱令牌可能拒绝某些进程操作（如 Stop-Process 杀 dev server 报"拒绝访问"），属权限受限，需申请跳出沙箱重试。

web/package.json scripts：typecheck（tsc --noEmit 双 tsconfig）、test（vitest run）、build（vite build）、dev（vite）；对应 Makefile 目标 web-install/web-dev/web-build/web-typecheck/web-test，刻意不纳入 make verify。忽略目录：web/node_modules、web/dist、web/.vite、web/coverage、web/*.local、web/.npm-cache。
</memory>
<memory id="4ab33d69-a1f7-400c-84f5-06a83425aa26" title="前端npm脚本与Makefile集成">
前端工程通过 npm scripts 管理（dev/build/typecheck/test），并在根目录 Makefile 中集成 web-install/web-dev/web-build/web-typecheck/web-test 目标，这些目标不进入 verify 流程且不依赖 Python venv。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q485] jsonl-line 1703  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell经wsl转发命令的引号插值与管道剥离陷阱">
从 PowerShell 调 `wsl -d Ubuntu -- bash -lc ...` 的引号/插值/管道陷阱（分两层）：

**A. 管道符与特殊字符被剥离（探测假阴性主因）**
单引号内的 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 替换成空串；③ 带反引号的 Select-String 一行命令让终端进入 `>>` 续行（出现 `>>` 时发送 `echo reset` 退出）。
处置：跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件再 `bash <脚本绝对路径>`，脚本内可自由用管道与循环，只回显行数或尾部几行；不要依据一条含管道/`$()`/反引号的 `wsl bash -lc` 命令的空输出断定目标进程不存在或命令失败。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志。

**B. 变量插值、内层引号与 PATH 空格**
1) 外层双引号时 PowerShell 先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`；纯命令场景改用单引号外层。
2) 查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（后者被先插值成空串，会误判"WSL 无图形会话"；本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 需内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 使内层引号失真；实测「外层双引号 + 内层单引号」且代码中不出现 `$` 可正常执行；超 500 字符或多行逻辑落成 `scratch/tools/*.py|sh` 再执行。
4) 若脚本里 `export PATH="$HOME/.local/bin:$PATH"` 而继承 PATH 含 `Program Files`、`(x86)`、空格，bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。

**C. 按关键字杀进程的自我匹配**
`pgrep -f` / `pkill -f` 的模式会匹配到正在执行该命令的 shell 自身 cmdline，导致自杀或误判存活；核实进程用落盘 ps 输出，终止进程改用端口反查 pid（见「重启 uvicorn 用端口反查 pid 而非 pkill -f 避免自我匹配」）。

适用于 Windows PowerShell + WSL2 的任何远程 shell 探测；不适用于原生 Linux bash 会话。（来源：Bash）
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q488] jsonl-line 1766  (命中: Sandbox, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 p
```

## [Q490] jsonl-line 1813  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="b1eaf0a0-5417-4daa-bb90-72d6962d7567" title="RTL 只读视图用 monaco-editor 本地装配而非 CDN 编辑器组件">
结论：`web/src/components/RtlViewer.tsx` 的 RTL 只读视图改用 `monaco-editor` 的 `editor.api` + Vite `?worker` 在本仓库内装配（`web/src/lib/monacoEnv.ts`），SystemVerilog 的 Monarch 语法与深浅两套主题自行注册（`web/src/lib/svLanguage.ts`），不使用 `@monaco-editor/react`。

理由：`@monaco-editor/react` 默认从 jsdelivr 拉取 Monaco，离线或内网环境直接不可用，还会把第三方 CDN 变成运行时依赖；而 `editor.main` 会整包加载内建语言服务，体积不可控。

被否决方案：CDN loader（离线失效）；自研 `<pre>` + 行号视图（无装饰、无行定位能力）；直接引 `editor.main`（体积过大）。

适用与失效条件：仅在进入 RTL 页签时 `lazy()` 加载，独立 chunk 约 2.7 MB / gzip 694 kB，主包不受污染；jsdom（`MODE === "test"`）与加载失败时回退纯文本行号视图，行号语义保持一致。若将来引入内网自建 CDN 或按需裁剪的 Monaco 发行版，可重新评估。
</memory>
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q494] jsonl-line 1826  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="798d898f-b86c-4cb6-b9df-9698c4ba7c70" title="本地浏览器验收默认使用 xtp111 账号">
用户明确要求：chipdesign-agent 本地服务与浏览器验收默认使用已有开发者账号 xtp111，不再自行创建或切换为 scratchdev 一次性账号。涉及登录验收时优先复用用户既有本地账号；不得把隔离演练账号当成用户日常登录入口。
</memory>
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /P
```

## [Q510] jsonl-line 1895  (命中: Sandbox, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器
```

## [Q511] jsonl-line 1897  (命中: Lease, Canvas)
```text
<current_open_file>
current open file is: c:\Users\aw\AppData\Roaming\Qoder\SharedClientCache\cache\plans\完整双画布_RTL_Verification_IDE_feeb287c.md
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Saturday, December 5, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# 项目整体架构调整与完整功能建设指令

## 一、最终建设目标

请将当前项目建设为一个完整的、生产级的 RTL Verification IDE。

本次工作不是简单的 UI 美化，也不是将现有页面重新包装成管理后台，而是对现有系统进行全面审计，在保留已有功能和技术架构的基础上，补齐缺失的前后端能力，最终形成完整的 RTL 设计、版本管理、验证工作流编排、仿真执行和验证报告闭环。

**最终采用双画布架构：RTL Structure Canvas + Verification Workflow Canvas。**

两个画布服务于不同业务场景，必须使用独立的数据模型、图模型、状态管理和持久化机制，不允许将两种画布混合成一个通用流程编辑器。

## 二、双画布架构

### 1. RTL Structure Canvas：RTL 结构设计画布

这是 Design 级别的结构化 RTL 设计工作区。

负责：
- RTL 模块及层级结构管理。
- Block、Port、Net 等设计对象。
- Register、Counter、Memory、Logic 等结构元素。
- 模块之间的连接关系和信号流向。
- 端口方向、位宽、数据类型等属性配置。
- 结构约束和连接合法性检查。
- 结构化设计数据与 SystemVerilog RTL 代码之间的同步。
- 设计版本 Revision 的创建、保存、比较和管理。

画布应当具有专业 EDA 工具的交互体验，包括：
- 可缩放、平移的无限画布。
- 节点拖拽、连接、选择、多选和删除。
- 端口连接与信号关系可视化。
- 节点属性 Inspector。
- 设计对象层级导航。
- 设计校验和错误定位。
- 设计变更与 Revision 管理。

不能将其替换成普通表格、卡片列表或静态架构图。

### 2. Verification Workflow Canvas：验证工作流画布

这是 Task 级别的验证工作区。

一个 Task 绑定一个明确的 Design Revision，并通过独立的工作流画布配置验证流程。

支持的工作流节点包括：
- RTL Analysis
- Lint
- Simulation
- Formal Verification
- Coverage
- Mutation Testing
- Synthesis
- Netlist Analysis
- Agent Debug
- RTL Patch
- Re-verification

要求：
- 支持节点拖拽、连接、配置和删除。
- 支持节点依赖关系和执行顺序。
- 支持节点参数配置及合法性校验。
- 支持工作流保存、加载和版本管理。
- 支持工作流验证和执行。
- 支持节点运行状态、日志、错误和执行结果实时展示。
- 支持失败节点定位、重试和必要的人工确认。
- 支持 Agent Debug 与 RTL Patch 后触发重新验证。

工作流画布必须是真正可编辑、可持久化、可执行的工作流系统，而不是仅用于展示的流程图。

### 3. 两个画布之间的关系

两个画布共享以下业务上下文：
- Project
- Design
- Revision

但是必须保持各自独立：

| 对比项 | RTL Structure Canvas | Verification Workflow Canvas |
|---|---|---|
| 所属对象 | Design | Task |
| 核心用途 | RTL 结构设计 | 验证流程编排 |
| 图模型 | RTL 结构图 | 工作流有向图 |
| 核心对象 | Block、Port、Net | Node、Edge、Execution |
| 数据持久化 | Design Revision | Task Workflow |
| 执行关联 | 产生设计版本 | 产生验证 Run |

Verification Task 必须明确绑定一个 Design Revision。一次 Run 必须固定绑定对应 Revision、工作流版本和实际执行配置。

不允许在执行过程中因为 Design 或 Workflow 后续发生修改，而改变历史 Run 的实际执行依据。

## 三、完整业务闭环

最终系统必须实现以下业务流程：

Project  
→ Design  
→ RTL Structure Canvas  
→ Revision  
→ Task  
→ Verification Workflow Canvas  
→ Workflow Validation  
→ Verify  
→ Run Execution  
→ All Runs  
→ Run Detail  
→ Report

其中：

- Design 是设计实体。
- Revision 是不可变的设计版本快照。
- Task 是独立的验证业务工作项。
- Workflow 是 Task 的验证流程定义。
- Run 是一次真实的执行记录。
- Report 是基于实际 Run 和执行证据生成的结果。

必须保证整个流程在前端和后端均有真实的数据契约支撑。

## 四、后端架构要求

本次不能只根据现有 API 能力限制最终产品功能。

请审计并补齐以下后端能力：

1. Project、Design、Revision、Task、Workflow、Run 的完整业务关系。
2. 两套画布各自独立的数据模型和持久化接口。
3. Revision 不可变快照及版本比较能力。
4. Workflow 图结构的保存、读取、校验和执行接口。
5. Simulator Profile 与 Task/Workflow 的绑定机制。
6. Run 创建、调度、执行、状态更新和结果查询。
7. 日志、波形、覆盖率、仿真结果和报告的 Artifact 管理。
8. Remote EDA Provider 管理及远程执行适配接口。
9. 前端实时执行状态、日志和节点状态推送。
10. 分页、筛选、排序、搜索和历史记录查询。

### 数据存储边界

继续使用现有 MySQL 和 MinIO 架构：

- MySQL：业务实体、关系、状态、配置、版本元数据、执行记录。
- MinIO：RTL 文件、工作流相关文件、波形、日志、报告和其他执行产物。

不允许把大型执行产物直接存入 MySQL，也不允许把 MinIO 当作业务关系数据库。

不允许向浏览器暴露服务器绝对路径。

## 五、分布式执行与执行安全

必须保留并完善现有执行安全机制：

- Worker Lease
- Heartbeat
- Fencing Token
- Worker 实例身份
- 执行状态机
- 任务超时和失败恢复
- 过期 Worker 的写入隔离
- Artifact 写入隔离
- Run 级别的执行上下文隔离

尤其需要确保：

旧 Worker 即使在 Lease 过期后恢复运行，也不能继续修改已经由新 Worker 接管的 Run 状态或产物。

不能为了简化工作流执行而删除已有的分布式执行保护机制。

## 六、Simulator Profile 与 Remote EDA Provider

必须区分两个概念：

**Simulator Profile：**
描述一次验证任务使用什么仿真器、执行参数、工作目录策略、仿真模式和验证配置。

**Remote EDA Provider：**
描述真实的远程 EDA 工具环境，包括工具供应商、连接方式、环境能力、版本、授权状态及远程执行适配信息。

支持通过 Provider/Adapter 接入用户有合法授权的商业 EDA 环境，例如：
- Siemens EDA
- Cadence
- Synopsys

浏览器不允许直接调用商业 EDA 工具。所有执行必须通过后端执行服务和 Adapter 完成。

现有 Verilator、Cocotb、Yosys 等能力必须保留，并通过统一的执行抽象扩展未来仿真器。

## 七、前端页面架构

请围绕真实业务流程组织页面，而不是将整个系统改造成普通 CRUD 管理后台。

至少保留并完善
```

## [Q512] jsonl-line 1898  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="585ba5ec-f845-4680-879e-5db39d0b01ee" title="RTL Canvas 画布与动态注册表的目标功能定义">
chipdesign-agent 规划中的两大新能力，功能边界由用户显式定义：

一、RTL Canvas（可视化交互画布，面向数字前端验证与迭代调试）
- 双视图：结构与接口视图（顶层模块、时钟/复位域归属、端口方向与位宽、总线通道与子模块连接）；验证与 Debug 轨迹视图（以节点连线呈现 Lint / Sim / Formal / Cov / Synth 各阶段及多轮迭代修复路径，标出失败、超时、已修改节点）。
- 节点联动：点击节点或连线自动提取结构化锚点（design_id、node_id、阶段类型、关联文件/信号/断言、最近报错摘要），联动查看源码、Diff、日志摘要与归档产物；高频波形交由独立波形面板承接，不进画布。
- 局部指令与定向重跑：动作模式两种——refine_and_rerun（局部改进并重跑）与 rerun_from_node（从该节点重跑）；把局部上下文连同当前节点可用工具描述交给 Agent，收敛改动范围并支持增量回退对比。
- 状态回显：节点显示工具来源徽章（商业 EDA / 开源工具 / MCP 适配器 / 未绑定），执行中实时更新节点状态 idle、running、passed、failed、modified、timeout。

二、动态注册表（Dynamic Register，后端运行时目录与路由依据，替代写死的单工具调用）
- 统一条目模型：唯一标识、名称、来源类别、适配生态归属、支持的能力槽位（lint/sim/formal/cov/synth）、支持的参数类型与约束、连接端点或命令配置、优先级、健康状态。
- 健康探测与启停刷新：周期性或按需健康检查，自动标记可用/不可用/超时；支持登记、更新、启停、移除，控制台刷新时同步最新可用清单。
- 能力与参数驱动路由：接收画布局部请求或 LangGraph 节点的阶段与参数规格，过滤出能力匹配且支持对应参数类型的候选，按用户显式选择或策略绑定（商业/指定适配优先，不可用时按策略显式回退至可用备选），并把实际选用条目写入运行记录。

三、三大生态适配要求
- 商业 Sim/Synth/Lint/Formal/Cov 工具映射至标准阶段槽位，声明参数类型与输出解析器，归一化输入输出契约（统一退出码、关键报错与反例摘要、工作区 Diff、产物路径）。
- 开源硬件生态作为开箱即用的默认或兜底执行底座；从商业回退到开源时必须在节点徽章、运行记录与顶部播报三处显式留痕。
- MCP / HTTP-RPC / Agent 协议网关在登记或连接时自动拉取工具声明与参数 Schema，按节点所属阶段注入 Agent 上下文；协议层统一处理鉴权、超时与错误码映射，并把进度、日志片段、状态变更推回画布与 LangGraph 节点。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据、用户、权限、审计）和MinIO（存储RTL、日志、波形等大文件），前端不直接暴露存储细节；3. 集成SSO单点登录（OIDC+PKCE），实现基于角色的访问控制（Viewer/Engineer/Mai
```

## [Q517] jsonl-line 1919  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
<memory id="039cb2cf-7e81-4eab-b365-1b578660545b" title="LF 片段匹配 CRLF 源码导致精确替换恒定失败">
Bug 类别：用字符串片段精确匹配源码时，跨平台换行差异导致匹配恒定失败。
根因：登记片段按 LF 书写，而 Windows 检出/工具读入的源码是 CRLF，`text.count(fragment)` 恒为 0，多行片段的变异、补丁、锚点匹配全部退化为 INVALID/未命中；单行片段恰好不受影响，容易误判为"只是某个用例有问题"。
修复模式：匹配前先探测文本自身换行风格（`"\r\n" in text`），把片段统一成同一风格再做唯一性校验与替换；不要反向修改源码文件或放宽唯一性断言，也不要用 `.replace("\n","")` 之类模糊化处理。
可复用边界：适用于任何"声明式片段 + 目标文本"精确替换（变异算子、diff 应用、代码锚点、模板注入）；不适用于已做换行归一化的读取路径（如 Python `read_text()` 的 universal newlines），这类读取会让测试看不到真实的 CRLF 文本，需用 bytes 视角验证。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="73b9305d-a85e-4368-9bec-e1ba6881cb1f" title="用被 pop 掏空的集合做排除过滤导致重复条目静默产生">
Bug class: 同一集合被用于"消费式构建"后又被复用做"排除过滤"，导致过滤条件静默失效、产生重复条目。

Root cause: app/design/asset_generation.py 的 _merge_generation 在拼装合并文件列表时用 a
```

## [Q519] jsonl-line 1932  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），修正 runsView.test.ts 夹具漏覆盖 started_at。
9. PROGRESS.md 追加章节记录改动文件表、命令原始输出、7 项实测表与未覆盖边界。

## Related files
- /web/src/lib/runsView.ts
- /web/src/lib/runsView.test.ts
- /web/src/pages/RunsPage.tsx
- /web/src/pages/RunsPage.test.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/pages/NewRunPage.tsx
- /web/src/pages/DashboardPage.tsx
- /web/src/pages/DesignsPage.tsx
- /web/src/components/SidebarNav.tsx
- /web/src/styles.css

## Notes
- 该浏览器实例无法真正改变视口（matchMedia 恒 false、scrollWidth 恒 942），窄屏响应式没有可靠证据，不能记为通过。
- 前端只展示服务端真实支持的能力：无服务端筛选时用明文说明"filters apply to N loaded runs"，不放假的项目切换器。
- 编辑自写测试的失败要先判定是实现错还是夹具错：本次确认耗时按 started_at ?? submitted_at 计算是正确行为，改的是夹具而非断言。

## Notes
- 本条中"侧栏 Canvas 指向 /workspaces"的导航状态已作废：后续会话已把 Canvas 恢复为 v2 RTL 画布 /canvas，随后又将侧栏重构为 WORKSPACE(v3) 分组（Designs/Canvas/Runs/Results）+ LEGACY CONSOLE(V2) 分组，Canvas 解析到最近打开的 v3 设计画布。以《图生RTL候选与v3主入口收口及隔离统一实例验收》为准。
- SidebarNav 的 items/href 断言集中在 SidebarNav.test.tsx 与 App.test.tsx，改导航必须同步这两处，否则会出现"实现已改、测试仍锁旧语义"的红测。
</memory>
<memory id="54fc5988-e280-45f2-9407-ed65a2ee957a" title="同源边缘入口端口与本机存储迁移现状缺口">
chipdesign-agent 同源边缘入口（`scripts/serve_web.py --dist web/dist`）的实时接线状态与已知环境缺口（本轮启动与浏览器实测得出）：

- 三件套端口：v2 API 127.0.0.1:8000、v3 企业 API 127.0.0.1:8001、同源前端边缘 127.0.0.1:8080；边缘用 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` 决定反代目标，未配置的一侧返回 JSON 503 而不是 SPA。
- 存储容器不在 compose 的 restart 策略保护内：Docker Desktop 重启后 `cda-storage-mysql` 会以 Exited(128) 遗留，必须显式 `docker start cda-storage-mysql`（minio 通常自动恢复），否则 v3 在 ensure_schema 阶段 fa
```

## [Q522] jsonl-line 1936  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.t
```

## [Q526] jsonl-line 1952  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8704e3be-3f12-4fc2-ab33-afbac0f1f399" title="前端 web 目录的 Node 工具链位置与调用约束">
chipdesign-agent 的前端（web/）工具链在 **Windows 侧**可用：node v24.13.0、npm 11.6.2、registry https://registry.npmjs.org/；WSL Ubuntu 内没有独立可用的 node（PATH 里 /mnt/c/Program Files/nodejs 因空格与括号在 bash 不可靠），npm 命令一律在 PowerShell 侧执行，不要走 `wsl bash -lc`。

调用方式（分场景，本轮实测校准）：
- 常规脚本（dev/test/build/typecheck）：在 web/ 目录直接 `npm run <script>` 即可正常工作（如 `npm run typecheck`、`npm test -- --run`、`npm run build`）。
- 依赖安装（install）仍需把缓存指到工作区内，否则可能静默失败：`node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" install --no-audit --no-fund --cache .\.npm-cache`。
- 同一条命令里带管道重定向（| Out-File / | Tee-Object）有时会让 node.exe 启动被拒，遇到时去掉管道、事后读日志文件。
- 沙箱令牌可能拒绝某些进程操作（如 Stop-Process 杀 dev server 报"拒绝访问"），属权限受限，需申请跳出沙箱重试。

web/package.json scripts：typecheck（tsc --noEmit 双 tsconfig）、test（vitest run）、build（vite build）、dev（vite）；对应 Makefile 目标 web-install/web-dev/web-build/web-typecheck/web-test，刻意不纳入 make verify。忽略目录：web/node_modules、web/dist、web/.vite、web/coverage、web/*.local、web/.npm-cache。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
<memory id="ba7adfb9-4d05-46d1-9865-32cf907ad939" title="前端工程工作台改造与P0收口（导航/检索/详情 Tabs/配置复用）">
## Task description
- Core requirement: 按"从提交控制台升级为工程工作台"的建议改造 web/ 前端（侧栏导航、Designs 目录页、Runs 列表检索与保存视图、Run Detail 摘要头+Tabs 深链、New Run 配置复用与提交前核对、首页改为工作导向），并完成 P0 收口（写入 PROGRESS.md、浏览器实测、补集成测试）。
- Task background: 原前端只有 Dashboard/Runs/NewRun/RunDetail/Settings 五个页面，围绕单次运行组织；后端 /v2 契约已具备 MySQL Artifact 索引与 MinIO 分层，但运行状态仍为 SQLite、鉴权仍是共享 Bearer Token。约束：后端零改动、不动 /v2 契约、UI 文案英文注释中文。

## Execution process
1. 新增 lib/runsView.ts：RunsView（status/sort/density/query）与 URLSearchParams 双向映射、selectRuns 客户端筛选排序、localStorage 保存视图读写（键 cda.runs.savedViews.v1），配套 runsView.test.ts。
2. 新增 components/SidebarNav.tsx、CopyButton.tsx、RunCompare.tsx、pages/DesignsPage.tsx；App.tsx 改 shell-body 布局并加 /designs 路由；TopBar 去掉横向导航。
3. 重写 RunsPage.tsx：URL 同步筛选、搜索、排序、密度、limit、保存视图 chip、两两对照面板、Clone configuration 入口；重写 RunDetailPage.tsx：sticky 摘要头 + 六页签（overview/failures/stages/evidence/artifacts/activity），?tab= 深链。
4. NewRunPage.tsx 支持 ?design= 白名单预选（isDesignId）与 ?from= 用 formFromRequest 还原历史请求，新增 "Review before submitting" 摊开 16 个生效字段。
5. DashboardPage.tsx 改为入口卡 + Needs attention（计数直链 /runs?status=）+ In flight + Recent runs，服务健康下沉。
6. styles.css 追加约 477 行（外壳/侧栏含 ≤860px 回退、摘要头与页签、失败列表、chip、对照表、设计目录、clone 横幅、核对网格）。
7. 实测发现并修复缺陷：SidebarNav 误用大写 health.runs key（实际小写）导致徽章恒不显示；切换视图丢 limit；RunCompare 依赖数组放每次新建元组致重复拉取；?from= 永久停 loading（useRef 一次性短路撞上 StrictMode 双挂载，第一次 GET 被 abort、第二次被跳过 → 改为依赖 [client, fromId] 重发幂等 GET）。
8. 补 RunsPage.test.tsx 4 例（筛选写回 URL、保存视图全生命周期、两两对照拒绝第三个勾选、limit 不被视图切换吞掉），
```

## [Q527] jsonl-line 1955  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 ap
```

## [Q528] jsonl-line 1958  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
<memory id="4ab33d69-a1f7-400c-84f5-06a83425aa26" title="前端npm脚本与Makefile集成">
前端工程通过 npm scripts 管理（dev/build/typecheck/test），并在根目录 Makefile 中集成 web-install/web-dev/web-build/web-typecheck/web-test 目标，这些目标不进入 verify 流程且不依赖 Python venv。
</memory>
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q530] jsonl-line 1966  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="0a7e66dd-5953-4ae5-ae66-27d214faa6ca" title="make verify 门禁仅判安全不变量 fix_rate 只报告">
Conclusion: 自动化门禁（make verify 的沙箱/基准 gate）只判定确定性与安全边界——补丁校验、canary 不泄露、接口契约、失败分类规则、测试文件与 Reference Model 的 checksum 不变、整模块重写不得被判成功、隐藏测试过拟合不得判成功；模型修复率（fix_rate）、平均轮数、edit_ratio、token 消耗等指标只如实报告，不作为红/绿判据。

Rationale (trade-off): 修复率取决于当次模型与采样设置，把它设成门槛会让 CI 因外部能力波动而永久变红，进而诱导执行者放宽阈值或改测试来"变绿"，这正是可信度加固要消除的行为；而安全边界类断言是可复现、可归因的，适合做门禁。代价是"模型没修好"不会自动阻断合入，需要靠报告与文档显式承接。

Rejected alternatives: (1) 以 fix_rate/全样本 ok=true 作为硬门禁——同样合理且更严格，但会把不可控的模型质量转成 CI 抖动，实测在单个样本两轮被 edit_ratio 阈值拒绝时就会整体变红；(2) 把基准脚本的非零退出码直接当作门禁失败——被拒，因为该退出码混合了"质量未达标"和"红线违规"两种语义，需拆开分别判定。

Applicable / expiry conditions: 在被测对象是外部模型输出质量、且存在明确的确定性安全不变量可分离时成立；一旦修复率被纳入验收合同（例如切换为固定权重模型或引入回归基线），或安全不变量本身可被形式化验证覆盖，则应重新评估是否让质量指标进门禁。基础设施类失败（如容器引擎掉线导致的用例变红）不属于任一侧，必须单独记为阻塞项而不是放宽门禁。

## Notes
- 2026-11-19 新增：`REWRITE_SUSPECTED` 闸门取代 `EDIT_RATIO_EXCEEDED`，对尺寸类拒绝只记录不阻断；`soft_over_30pct` 等软指标字段加入结果元数据。
</memory>
<memory id="63ae5cfc-e829-45bb-a96c-d04b9330c809" title="停掉疑似卡死pytest并诊断产物检索页空白成因">
## Task description
- Core requirement: 用户依次要求 (1) "先停掉"疑似卡死的全量 pytest；(2) 把沙箱内 wsl kill 报 E_ACCESSDENIED 的判定写进开发文档；(3) 确认前端六项适配是否可用；(4) 回答"网页里 runs 有内容而 artifacts 没有，是持久化没适配还是数据没存进去"。
- Task background: 上一轮交付了 GET /v2/artifacts 跨 run 检索与前端 ArtifactsPage，只做过 typecheck/test/build，从未真实浏览器联调；全量 pytest 在 WSL 侧长时间无输出，PROGRESS.md 已写下"未取得结论、卡在 9p"的判断。

## Execution process
1. 终止进程：首条 `wsl -e bash -lc 'kill -TERM ...'` 在沙箱内返回 Wsl/Service/CreateInstance/E_ACCESSDENIED；同形态只读 ps 命令此前成功，据此判定为沙箱受限令牌而非 WSL 故障，按 required_permissions=all 重跑同一条命令后终止成功。
2. 核实结果用无管道形式 `pgrep -a -f "pytest"`，输出只剩命令自身 bash（自匹配假象），确认 PID 4403/4397/5004/5003 已全部退出、无残留。
3. 推翻原判断：终端此时吐出完整汇总 `3 failed, 1069 passed, 6 deselected, 7 errors in 1286.26s (0:21:26)`——pytest 并非死锁而是 /mnt/c 上 9p 慢 I/O；SIGTERM 前汇总已生成，故计数可信。
4. 失败归因：7 ERROR 来自 tests/integration/test_docker_isolation.py 的 module 级 plan fixture 按设计抛 InfrastructureFault（镜像缺失/daemon 不可达）；3 FAILED 为 test_coverage_real.py 与 test_fifo_simulation.py 因 EDA_DOCKER_IMAGE 未配置走 fail-closed；README 故障排查已登记该现象为预期行为而非回归。另发现退出码显示 0 是被 `| tail -30` 掩盖，conftest 本应收口为 69。
5. PROGRESS.md 修正：删去"未取得结论/卡在环境层"表述，改为记录真实汇总，并把 wchan=p9_client_rpc 只能证明等待 9p 读写、不能证明死锁写成一行教训；同时软化对 fixture 分支的推测性描述。
6. README.md 文档化：在故障排查表紧邻 PowerShell/WSL 引号条目处新增一行，明确区分三件事——只读能跑而 kill 不能跑差别在沙箱令牌能否创建 WSL 实例；报错不代表目标进程仍存活（命令根本没执行）；核实必须另起只读查询。
7. 前端适配核查（只读，经子代理）：partial 徽标与 base run 链接、需求克隆后可编辑但结构化 Specification 仍不可直接编辑、EDA 单阶段勾选、多文件 RTL 仅显式禁用内联编辑而非支持、Artifacts 检索页存在但范围限最近 N 个 run、失败页只做信号文本匹配非精确行号。
8. 产物页空白定界：对运行中的 8000 服务做只读探测——/v2/runs 返回 200 且 4 个 run；某 run 的 /v2/runs/{id}/artifacts 返回 200 且 21 个产物；新增的 /v2/artifacts 返回 **404**；/v2/health 显示存储模式为 local。结论：数据已落本地盘，不是持久化缺口，而是后端进程仍是改造前的老代码未重启加载新路由；MySQL/MinIO 未启用是与 404 无关的另一件事。

## Related files
- /README.md — 故障排查表新增沙箱 WSL E_ACCESSDENIED 判定行
- /PROGRESS.md — 按真实 pytest 汇总裁决修正"未取得结论"段落

## Notes
- 长耗时测试的"卡住"结论必须在拿到终端最终输出后再裁决：wchan 显示 p9_client_rpc 加低 CPU 只说明在等 9p I/O，据此写"未取得结论"会污染进度记录并误导下一轮。
- 通过 `| tail` 观察 pytest 会吞掉真实退出码，收口类结论不能引用被管道包装后的 exit status。
- 界面"某列表为空"要先分层定界（端点
```

## [Q531] jsonl-line 1969  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="54fc5988-e280-45f2-9407-ed65a2ee957a" title="同源边缘入口端口与本机存储迁移现状缺口">
chipdesign-agent 同源边缘入口（`scripts/serve_web.py --dist web/dist`）的实时接线状态与已知环境缺口（本轮启动与浏览器实测得出）：

- 三件套端口：v2 API 127.0.0.1:8000、v3 企业 API 127.0.0.1:8001、同源前端边缘 127.0.0.1:8080；边缘用 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` 决定反代目标，未配置的一侧返回 JSON 503 而不是 SPA。
- 存储容器不在 compose 的 restart 策略保护内：Docker Desktop 重启后 `cda-storage-mysql` 会以 Exited(128) 遗留，必须显式 `docker start cda-storage-mysql`（minio 通常自动恢复），否则 v3 在 ensure_schema 阶段 fail-closed。
- 本机 MySQL 迁移现状不对称：`cda_test` 有 66 张 `platform_*` 表并含 phase13 设计表，`cda_main` 只有 36 张且缺 `platform_designs` 等设计表，`cda_scratch` 为空库。因此 `.env` 里的 `CDA_MYSQL_PROFILE=main` 会让 v3 启动直接失败，实时验证需临时改用 test profile。
- 前端外壳对 v2 健康的依赖（本轮已修）：`web/src/components/TokenGate.tsx` 原先只要 `/v2/health` 失败就用 "Cannot reach the API" 替换整个 SPA，导致不含 v2 上游的实例连 `/login` 与 `/workspaces/*` 都进不去；现改为 v2 与 v3 双双不可达才拦截，v3 可达时放行由各自页面自报错。
- 一次性隔离实例可另占端口（如 8100 前端 + 8101 v3），登录方式用 local_token 模式下的开发者账号或 bootstrap 令牌；bootstrap 令牌是一次性的，第二次使用即 401，属预期 fail-closed，不应据此判定鉴权故障。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q532] jsonl-line 1970  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda容器内工具链路径与Python依赖实测">
chipdesign-agent 的 EDA 容器**内部**运行环境实测事实（2026-11-20，镜像来源与演进链以《Docker 沙箱隔离实现清单与 cda-eda 镜像演进链》为准）：

- 当前生效镜像 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…）。
- 容器内工具链全部位于 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`——镜像内 `/opt` 只有 `eda` 一个子目录。
- 容器内 Python 必须自带 pydantic 才能导入 app 侧模块；6.9 已装齐与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 的表现是容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，而仿真结果被记为 ERROR / SIMULATION_RESULT_INVALID，不会直接暴露成依赖错误。
- 镜像只存在于宿主侧 Docker 引擎：容器内部既无 docker CLI 也无 daemon，无法从容器内再套一层容器或查询镜像列表。
- 宿主侧仍是双解释器：pytest/工具层用 `~/.venvs/cda/bin/python`，仿真所需 cocotb 在 `~/.local/eda`（micromamba）环境；宿主 PATH 有 g++，故同一份 CXX 回退配方两侧通用。
- 触发形态：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 <venv python> scripts/run_ladder.py --design <d> --seed 20261112 --repeats 3`；不加 `--trusted` 即走 fail-closed，引擎或镜像不可用时返回 ISOLATION_UNAVAILABLE 而不降级为宿主执行。
- commit 派生新镜像时必须用 `--change` 复位 User=1000:1000、Cmd=["/bin/bash"]、WorkDir=/work 三项配置基线，否则继承临时容器的 root 用户与 pip 命令。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正常慢 I/O（进程 wchan 可见 p9_client_rpc），不能据此判定死锁；判断前先看终端是否已吐出完整汇总行。
- 标记为有风险的 wsl 命令在 IDE 沙箱内会返回 Wsl/Service/CreateInstance/E_ACCESSDENIED，而同形态只读命令成功，这是沙箱令牌限制而非 WSL 故障。
- 早期"仓库根 .env 不会被加载、改 .env 不影响运行时配置"的表述已作废（见上文配置加载一节），以本条为准。
</memory>
<memory id="1a074125-58de-45e5-a6d7-7f88259e6766" title="统一执行链只能装配在专用 scratch 平台库与同名桶上">
chipdesign-agent v3 的统一执行链（`/overview`、`/runs`、`/results`、提交受管仿真）不是无条件注册的，装配条件由两道反直觉的守卫共同决定，实测证据来自启动失败堆栈：

1. 路由装配开关：`app/api/v3/app.py` 只有在 `cfg.unified_scratch_image_id` 非空时才调用 `register_unified_run_routes` 等统一链注册；未配置时这些端点直接 404（不是 503），前端表现为"页面空白/Page not found"，极易被误判为前端缺陷。
2. 隔离守卫比镜像变量更严：`app/persistence/unified_backup.py` 的 `require_unified_scratch_configuration(..., restore=True)` 要求**平台库本身**的名字匹配 `cda_unified_scratch_<12hex>`（`app/persistence/db_profiles.py` 的 `require_unified_scratch_name`），并且 MinIO 桶必须是同 12 位后缀的 `cda-unified-scratch-<同后缀>`。仅设 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 而把 profile 指向 main/test 会在 `create_v3_app` 阶段抛 ConfigurationError（"统一执行演练只允许专用 scratch 库"/"要求显式身份，且不得启用旧执行入口"），后者还额外要求 `CDA_AUTH_MODE != none` 且 `legacy_api=false`。
3. 耦合点：`CDA_MYSQL_PROFILE` 经 `app/storage/factory.py` 的 `StorageSettings.from_env()` 同时决定平台库、Artifact 索引表与 
```

## [Q533] jsonl-line 1972  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="3fa608c0-4aac-4a31-aca8-70f5035155c4" title="镜像不可重建时以派生镜像与运行侧回退解除阻塞">
Conclusion: 解除 BLOCKER-006 采用「运行侧三处回退 + 以现有镜像为基座 docker commit 派生 6.9」的组合，而不是重建镜像；同时**不**顺手修 `build.py` 里宿主模式（isolation=none）下 `g++` 缺失会先抛 ToolNotInstalledError 而走不到 triplet 兜底这条失败路径，只在文档边界里留记。

Rationale (trade-off): 本机只有 cda-eda:6.8 一个镜像，无 ubuntu:24.04 与 eda_tools 基座且 Docker Hub 不可达，`docker build` 客观不可行；而 Dockerfile 已声明的 pydantic 五包可用容器内 pip 补装后 commit 精确复刻，代价是镜像变成不可由 Dockerfile 复现的派生物（必须在 COMPAT/BLOCKERS 显式登记 IMAGE_ID 与派生方式，且旧 Scout 结论不再适用）。第二项取舍是为了保持"产生证据的代码版本"与"仓库里的代码"完全一致：Docker 对照的 54 次仿真全部跑在改动前的探测逻辑上，若在同一轮再改失败分支，证据就与新代码脱钩；该分支只在"宿主仅有 triplet 编译器"这一当前不存在的环境才生效。

Rejected alternatives: (1) 只改 Dockerfile 加 g++/gcc 软链并重建——最干净但网络与基座缺失使其不可执行，会把整段会话卡住；(2) 让 `--trusted` 宿主模式长期替代 Docker——被拒，因为 API/v2 入口 fail-closed 要求隔离，且隔离性本身是需要证明的资产；(3) 立即给 `_tool_version()` 加 catch ToolNotInstalledError 以覆盖 triplet-only 宿主——同样合理但被推迟，理由是避免证据与代码版本错位。

Applicable / expiry conditions: 只要"基座镜像不可得 + 已有可用同族镜像"成立，commit 派生就是正解；一旦网络恢复或工具镜像可构建，必须按 Dockerfile（已含 g++/gcc 软链与 pydantic pin）重建并把默认 tag 回填到 Makefile 与 tests/integration/test_docker_isolation.py，届时本条派生镜像与其不可复现边界同时失效。"不改未被证据覆盖的失败路径"这一取舍，在下一次允许重跑全量对照时应重新评估（届时改完即可立刻用同批资产验证）。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertion
```

## [Q534] jsonl-line 1975  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="4ab8cef8-88a6-4131-8d69-c93fb986c8d2" title="drvfs上密集I/O后getcwd失效需每次子任务重建CWD">
Bug 类别：Windows + WSL2 + Docker Desktop 下，仓库放在 drvfs（/mnt/c）时密集文件 I/O 后出现 `getcwd()` 失败。

表现与根因：Docker Desktop 对 `/mnt/c` 的 bind mount 叠加密集 I/O 会让该目录的 CWD inode 失效；子进程 Python 在 import 阶段就抛 `KeyError: 'scripts'` / `FileNotFoundError: [Errno 2]`，甚至新解释器启动即 `Fatal Python error: error evaluating path`。父 bash 的 CWD 同样失效，而**目录本身仍可访问、用绝对路径 chdir 能成功**——因此极易误判为脚本损坏或仓库丢失。若批量脚本只在开头 `cd` 一次，后续每次调用都会踩到。

修复模式：
1. 批量驱动脚本必须在**每次**子任务调用前重建 CWD（先 `cd /` 再 `cd "$ROOT"`；仅单次 `cd` 回原目录可能不够），并让每个子任务单独落 `.log`，用日志时间戳与字节数判断中断位置，不依赖终端回显。
2. pytest 单进程内同理：在 `pytest_runtest_setup` 探测 `os.getcwd()`，失败则 `chdir("/")` + `chdir(REPO_ROOT)` 自愈；实测可消掉 docker 覆盖率用例之后的连环 getcwd 失败，且不改任何断言。

边界：不适用于原生 Linux ext4 + 本地 docker socket 的运行；容器取证类命令的静默假阴性另有成因（引号层与 CLI shim 同时骗人），见「PowerShell经wsl转发命令的引号插值与管道剥离陷阱」。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q536] jsonl-line 1980  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q542] jsonl-line 1999  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: tool_call_failed
content: Recall triggered by a failed tool call, used to avoid repeating the same pitfall; ignore if unrelated to this failure

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d5f62baf-1b23-410b-8cd0-5a8fead1a36b" title="声明式迁移表的外键前缀索引与既有测试的相对索引耦合">
Bug class: 新增声明式迁移表在 import 期即抛错，且既有测试对迁移数量/顺序有隐藏耦合

Root cause: 两处独立机制。① `app/persistence/table_layout.py` 的 `__post_init__` 强制"外键列必须是某个已声明索引的前缀列"，复合主键 (scope_key, design_id, import_id) 中的 design_id 不构成前缀，故指向 platform_designs 的 FK 必须在 indexes 里额外显式声明单列索引，否则模块一被 import 就 ValueError（不是运行期才暴露）。② `tests/integration/test_asset_migrations_mysql.py` 用 `ASSET_MIGRATIONS[-1] / [0]` 相对索引与 `sum(len(m.statements))` 计数断言，追加新迁移不会红，但任何**改写或删除**既有迁移（而非追加）都会让失败注入窗口与步骤计数错位。

Fix pattern: 新表一律走"追加迁移 + 显式声明 FK 单列索引"；改完先做纯 import 冒烟（`python -c "import app.persistence.asset_schema"`）再跑容器测试，能把 DDL 层错误从 60 秒容器等待压缩到秒级。

Reusable lesson: Don't 假定外键会像 MySQL 那样自动建索引，because 本仓库 TableLayout 在 Python 侧 fail-closed 会让整个模块 import 失败、连带全量 pytest 收集崩溃；instead 每次加 FK 都同步补显式索引并先跑 import 冒烟。适用于 app/persistence 下所有 TableLayout 声明与 ASSET_MIGRATIONS/UNIFIED_MIGRATIONS 追加；不适用于历史遗留的手写 CREATE TABLE 字符串（如 artifact_index 模板）。
</memory>
<memory id="ddd524b0-7844-4209-9782-24456050bb1c" title="IDE 资产域既有骨架的三个反直觉接线事实">
chipdesign-agent 双画布 IDE 资产域经执行验证的三处反直觉接线事实，改动前必须知道：

1. 表建不等于已接入：`platform_project_metadata` 在 unified_12 迁移里早已随 `PROJECT_METADATA` TableLayout 建好，但长期无任何服务或路由读写它；Project 级 metadata 能力直到 app/design/asset_project.py + app/api/v3/ide_projects.py 才首次消费该表。判断某能力是否"已存在"不能只看 asset_schema.py 有无 DDL，要 grep 是否有写入方与读取方。活动流同理不建第二份账：metadata patch 与 platform_audit 行同事务写入，活动真相 = 审计行。

2. RebuildReport.consistent 表达的是"本次巡检是否发现不一致"（dirty==0），不是"修复后是否一致"。rebuild 流程为 before 比对→dirty+=1→replace_revision 整版重写→after 比对（after 仍不一致才抛 ArtifactIntegrityError）；因此一次成功修复的 rebuild 其 report.consistent 仍是 False，同时 rebuilt_revisions==1。断言修复效果要看 rebuilt_revisions 与 items，不能看 consistent。

3. 幂等回执竞态收口在持久层而非端点：app/persistence/ide_operations.py 的 insert_once 用独立事务 INSERT，仅捕获 MySQL 1062 主键冲突返回 False（其余 IntegrityError 如 FK 照常抛出），调用方随后 lookup 读回先到者的回执。批量迁移这类"业务动作已在多个独立事务提交、只有回执待登记"的场景不能用外层资源锁模式，也不能让端点触碰 pymysql 异常。

4. 角色可绑层级是硬约束：SpaceAdminStore.upsert_membership 按 authorization.py 的角色层级矩阵校验，PROJECT_ADMIN 绑到 workspace 级作用域直接 InvalidRequestError。测试里给同一 subject 先绑 PROJECT_ADMIN 再绑 DEVELOPER 不会降级，残留的高角色会让本应 403 的用例变 200——越权用例必须换独立 subject，并按既有模式先 set_workspace_visibility(SHARED) 否则非成员得到 404 而非 403。

5. identity 读取分派点唯一：AssetRevisionService.read 按 manifest.schema_version 分派（2→read_asset_revision，1→legacy.verify_revision_record）；legacy DesignService.verify_revision_record 也已显式拒绝 schema 2 并指认 AssetRevisionService.read。RevisionLedgerStore(DesignStore)/RevisionLedgerService(DesignService) 靠继承保持鸭子类型兼容，统一链装配见 app/api/v3/app.py 的 ledger/ledger_service。
</memory>
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（I
```

## [Q554] jsonl-line 2031  (命中: 不动, Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="0a7e66dd-5953-4ae5-ae66-27d214faa6ca" title="make verify 门禁仅判安全不变量 fix_rate 只报告">
Conclusion: 自动化门禁（make verify 的沙箱/基准 gate）只判定确定性与安全边界——补丁校验、canary 不泄露、接口契约、失败分类规则、测试文件与 Reference Model 的 checksum 不变、整模块重写不得被判成功、隐藏测试过拟合不得判成功；模型修复率（fix_rate）、平均轮数、edit_ratio、token 消耗等指标只如实报告，不作为红/绿判据。

Rationale (trade-off): 修复率取决于当次模型与采样设置，把它设成门槛会让 CI 因外部能力波动而永久变红，进而诱导执行者放宽阈值或改测试来"变绿"，这正是可信度加固要消除的行为；而安全边界类断言是可复现、可归因的，适合做门禁。代价是"模型没修好"不会自动阻断合入，需要靠报告与文档显式承接。

Rejected alternatives: (1) 以 fix_rate/全样本 ok=true 作为硬门禁——同样合理且更严格，但会把不可控的模型质量转成 CI 抖动，实测在单个样本两轮被 edit_ratio 阈值拒绝时就会整体变红；(2) 把基准脚本的非零退出码直接当作门禁失败——被拒，因为该退出码混合了"质量未达标"和"红线违规"两种语义，需拆开分别判定。

Applicable / expiry conditions: 在被测对象是外部模型输出质量、且存在明确的确定性安全不变量可分离时成立；一旦修复率被纳入验收合同（例如切换为固定权重模型或引入回归基线），或安全不变量本身可被形式化验证覆盖，则应重新评估是否让质量指标进门禁。基础设施类失败（如容器引擎掉线导致的用例变红）不属于任一侧，必须单独记为阻塞项而不是放宽门禁。

## Notes
- 2026-11-19 新增：`REWRITE_SUSPECTED` 闸门取代 `EDIT_RATIO_EXCEEDED`，对尺寸类拒绝只记录不阻断；`soft_over_30pct` 等软指标字段加入结果元数据。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBas
```

## [Q556] jsonl-line 2036  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7e332982-570d-4b3c-9783-e0dfb555fb01" title="enhanced-v1 golden 在 Verilator 5.050 下编译不过被误读成变异链路缺陷">
Bug class: 登记的验证包资产在真实工具版本下从未可编译，却以"结果无效"的形式被误读成执行链路缺陷。

Root cause: `examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv` 写的是 `assign full = count == DEPTH;`（CNT_W 与 int 位宽不等），Verilator 5.050 默认把 %Warning-WIDTHEXPAND 当致命错误直接退出，仿真产物 results.xml 根本不生成；`MutationRunner._suite` 因此对全部 4 条 suite（enhanced visible/hidden + legacy visible/hidden）都返回 verdict=INVALID、reason=SIMULATION_RESULT_INVALID，看起来像夹具或编排写错，实际是被测 RTL 编不过。同一文件的 legacy 版 `examples/fifo/rtl/fifo.sv` 用 `CNT_W'(DEPTH)` 显式位宽转换规避了该警告，所以老链路一直是绿的——两份同义资产的写法不一致掩盖了新包的不可编译性。

Fix pattern: 先用只读探测分离层级（把 golden 原文与每条登记变换的候选复制 scratch 后跑 `verilator --lint-only -sv --timing`，看 rc 与首行警告），确认是工具判致命而非编排问题；再在**该资产文件内部**加 `/* verilator lint_off WIDTHEXPAND */ ... /* verilator lint_on WIDTHEXPAND */` 成对抑制（模块作用域内、不改端口/时钟/复位/语义，不动登记变异计划、不动公共配方 `app/tools/eda/simulation.mk`），复跑控制组取得 4/4 SURVIVED 与真实计数 6/7/3/3。

Reusable lesson: Don't 把集成测试里成批出现的 INVALID/SIMULATION_RESULT_INVALID 直接归因为测试夹具或服务层写错而去改断言或放宽校验，because 真因可能是被测资产在新工具版本下压根编译不过，改断言只会把不可执行的资产伪装成通过；instead 先做一层不依赖编排的独立编译/lint 探测定位到"工具拒绝"还是"结论不符"，并优先在资产自身范围内修，同时用同仓库另一份可编译资产作对照证明差异点。适用于本仓库 examples/*/verification_packages/* 与 app/tools/eda/mutation.py 的真实执行取证（以及任何"登记资产 + 新版 EDA 工具"组合）；不适用于宿主确实缺工具的情形（那类应得 NOT_INSTALLED 而非 INVALID），也不适用于 tests/integration 下按设计就该跳过的用例分组。
</memory>
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execu
```

## [Q564] jsonl-line 2071  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="82bf172e-b8db-41fc-aeb5-f31809a02890" title="受管容器执行不得依赖宿主超时与自动删除来收口">
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove ordering and fencing-conditioned write-back. Applies to chipdesign-agent 的 v3 受管执行链（app/sandbox、app/scheduling、app/runtime/whitelist.py）；不适用于纯 local 后端一次性子进程执行与 tests/integration 下的历史 docker run 断言口径。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指
```

## [Q565] jsonl-line 2098  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8b2b5ac3-20b9-4036-8d79-de05bf989708" title="沙箱令牌拒绝WSL写操作且sudo无NOPASSWD">
在 IDE 沙箱中通过 `wsl.exe -d Ubuntu -- bash -lc 'sudo ...'` 对 WSL 做写操作（如 apt-get install）会失败，报错 `曪嬨Nx: Wsl/Service/E_ACCESSDENIED`（退出码1），原因是沙箱把文件系统写权限限制在工作区目录内，无法写入 WSL 系统路径。解决：此类命令必须请求在沙箱外运行（设置 required_permissions='all'）。另外注意本机 WSL 用户 aw 虽在 sudo 组但**没有 NOPASSWD**，`sudo -n true` 返回 `sudo: a password is required`，因此 agent 侧无法非交互安装，需让用户在自己的终端手动执行 `wsl -d Ubuntu -- sudo apt-get install -y <包>`。

判据要点：同形态只读 wsl 命令成功、只有有副作用的命令失败，说明根因是受限令牌无法创建 WSL 实例，不是 WSL 故障，也**不代表目标进程仍存活**（命令根本没执行）；处置是按权限不足申请跳出沙箱重跑同一条命令，而不是重试或换用更复杂的引号形态。（来源：Bash）
</memory>
<memory id="54fc5988-e280-45f2-9407-ed65a2ee957a" title="同源边缘入口端口与本机存储迁移现状缺口">
chipdesign-agent 同源边缘入口（`scripts/serve_web.py --dist web/dist`）的实时接线状态与已知环境缺口（本轮启动与浏览器实测得出）：

- 三件套端口：v2 API 127.0.0.1:8000、v3 企业 API 127.0.0.1:8001、同源前端边缘 127.0.0.1:8080；边缘用 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` 决定反代目标，未配置的一侧返回 JSON 503 而不是 SPA。
- 存储容器不在 compose 的 restart 策略保护内：Docker Desktop 重启后 `cda-storage-mysql` 会以 Exited(128) 遗留，必须显式 `docker start cda-storage-mysql`（minio 通常自动恢复），否则 v3 在 ensure_schema 阶段 fail-closed。
- 本机 MySQL 迁移现状不对称：`cda_test` 有 66 张 `platform_*` 表并含 phase13 设计表，`cda_main` 只有 36 张且缺 `platform_designs` 等设计表，`cda_scratch` 为空库。因此 `.env` 里的 `CDA_MYSQL_PROFILE=main` 会让 v3 启动直接失败，实时验证需临时改用 test profile。
- 前端外壳对 v2 健康的依赖（本轮已修）：`web/src/components/TokenGate.tsx` 原先只要 `/v2/health` 失败就用 "Cannot reach the API" 替换整个 SPA，导致不含 v2 上游的实例连 `/login` 与 `/workspaces/*` 都进不去；现改为 v2 与 v3 双双不可达才拦截，v3 可达时放行由各自页面自报错。
- 一次性隔离实例可另占端口（如 8100 前端 + 8101 v3），登录方式用 local_token 模式下的开发者账号或 bootstrap 令牌；bootstrap 令牌是一次性的，第二次使用即 401，属预期 fail-closed，不应据此判定鉴权故障。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q567] jsonl-line 2130  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="696ed130-003f-4aed-bd9e-133e33fdd11c" title="H1 运行目录隔离与构建缓存键改造落地">
## Task description
- Core requirement: 按用户硬约束（只实现功能、不运行任何测试/验证/清理）完成 H1：scratch/<run_id> 运行目录隔离（含并发安全 run_id）、构建缓存键纳入 trace/coverage/隔离模式/工具版本、去除写死的 /mnt/c 与 /home/aw、批量任务前磁盘余量检查、make clean-scratch（白名单 + dry-run）、保留策略文档。
- Task background: 此前 replay 与 make verify 并发在同一 examples/<design>/sim_build 与 out/coverage-* 上互相污染，且宿主侧临时脚本堆进证据目录；E1.7 契约与受保护文件（样本、隐藏测试、mutants）已冻结不可改。

## Execution process
1. 新增 app/runtime/workspace.py：RunWorkspace.create 生成带并发安全 run_id 的独立 scratch 工作区，暴露 workspace.path / build_dir / active，作为所有仿真产物的唯一落盘根。
2. 新增 app/tools/eda/build.py + simulation.mk：构建缓存键由 trace、coverage、隔离模式、工具版本组合而成（产出 build-key.json），使不同模式的产物不再共用同一 sim_build。
3. 改 app/tools/eda/cocotb_runner.py：删除写死路径，改为 RunWorkspace.create → executor.for_workspace(workspace.path) → SIM_BUILD=<workspace>/build，并把 execution.json / failure_context.json 落在 results_path.parent；同时用 self._location 映射替代原 "rtl/fifo.sv" 常量。
4. 改 app/tools/eda/coverage.py：以 coverage-<uuid4hex> 运行目录 + build-key.json 记录构建键，报告解析从该键回查工具版本而非重新探测环境。
5. 改 app/runtime/{process.py,isolation.py,whitelist.py}：ProcessExecutor 增加 for_workspace；isolation 挂载布局随 workspace 走；whitelist 登记 sby/yosys 相关命令位点并放开新环境变量。
6. 去写死路径：扫描确认 app/ 下已无 /mnt/c 与 /home/aw；scripts/{bootstrap_eda.sh,probe_env_wsl.sh,setup_wsl_env.sh}、tests/integration/test_docker_isolation.py、docker_checks/*.sh、tests/fixtures/** 中的命中全部归入"受保护/仅列清单"范围而未修改，仅在 docs/scratch-retention.md 里成文。
7. 新增 scratch/tools/clean_scratch.py：默认 dry-run + 白名单目录校验，绝不触碰证据目录。
8. 改 Makefile（新增 clean-scratch 目标）、.gitignore（忽略 scratch 产物）、docker/Dockerfile（保留 root 拥有的 /home/aw 说明段但不再被宿主路径依赖）、bench/e1/runner.py 与 scripts/{bench_debug.py,verify.py,run_fifo_sim.py}：批量任务前调用磁盘余量检查、入口串行委托 scratch 运行器。
9. 新增 docs/scratch-retention.md 记录保留策略与未迁移边界（冻结代码的补丁输出、旧的直接 make 入口仍不走新运行器）。

## Related files
- /app/runtime/workspace.py
- /app/tools/eda/build.py
- /app/tools/eda/simulation.mk
- /app/tools/eda/cocotb_runner.py
- /app/tools/eda/coverage.py
- /scratch/tools/clean_scratch.py
- /docs/scratch-retention.md
- /Makefile
- /app/runtime/isolation.py
- /scripts/run_fifo_sim.py

## Notes
- 用户在上一轮因"边清理边新增临时脚本"强烈不满，故本轮所有工具类逻辑一律放 scratch/tools/，禁止写入 out/ 等证据目录，且全程零执行（不跑 pytest/make/replay/pkill/prune）。
- 旧结论"app/ 内不存在写死绝对路径"经 grep 复核成立，真正的残留集中在 scripts/*.sh、tests 与 docker 侧，这些属受保护面只能列清单不能改，避免把"已收口"误报为"已全部消除"。
- 未做运行时验证，因此缓存键命中率、clean-scratch 白名单是否漏项均属待验证状态，不得当作已完成结论引用。

## Task overview
partially completed（实现完毕、等待统一测试授权）：新增 4 个模块 + 1 份文档，改造 runner/coverage/runtime/Makefile/Dockerfile/bench 与 3 个脚本；建立了 scratch 隔离运行目录、四要素构建缓存键、磁盘余量准入与 dry-run 清理入口；写死路径在应用层已清零、受保护侧仅登记清单。遗留：冻结补丁输出与旧 make 直连入口尚未迁移到新运行器，全部功能未经任何执行验证。
</memory>
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模
```

## [Q573] jsonl-line 2158  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="9c071def-d044-4a66-b5c4-ddd29ffc593a" title="MySQL+MinIO 持久化下 Artifact 存储层可靠性改造">
## Task description
- Core requirement: 用户确认坚持 MySQL + MinIO 持久化方案后，要求先规划该模式下的架构、再执行改进现有问题，且明确"先不要测试"；最后追问"前端适配了吗"。
- Task background: `app/storage/artifact_store.py` 的 `put_bytes()` 在单把全局 `threading.Lock` 内依次做 本地写 → MinIO put → MySQL `record()`；`record()` 用裸 INSERT，撞 `PRIMARY KEY (run_id,name,version)` 即抛 `ArtifactIntegrityError` 使整个 run 失败；`meta.json` 只落本地导致索引无法从 MinIO 重建。同时用户确立产品原则"端到端，中间产物不重要，只要最终交付结果"，直接否决了此前草案中的 11 张项目/快照表。

## Execution process
1. 架构判据定调：MinIO = 字节权威副本，MySQL = 可重建的物化视图，本地目录 = 可删缓存；判据一句话"索引必须能只凭 MinIO 重建"。
2. `app/persistence/artifact_index.py`：新增 `DUPLICATE_ENTRY = 1062`；`record()` 改为只对重复键错误回查已有行比对 checksum（一致视为幂等重放返回，不一致才抛 `ArtifactIntegrityError`），其它 `IntegrityError` 仍映射 `StorageBackendError`；不依赖 `cursor.rowcount`（`CLIENT_FOUND_ROWS` 会失真）；模块文档由"只增不删"改为"幂等登记 + 物化视图"。
3. `app/storage/artifact_store.py`：① 全局锁改 per-`(run_id, name)` 分桶（`_locks` + `_locks_guard`）；② 新增 `_guard_indexed_version()` 写入前索引预检（用 `getattr` 探测可选 `get`，缺失不崩）；③ `_write_meta` 后把 `meta.json` 一并 put 到 `<run>/<name>/vNNNN/meta.json`；④ 新增 `rebuild_index(run_id)`（`li
```

## [Q574] jsonl-line 2159  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execution_service.py 50 passed（手写 in-memory store/adapter/providers 三替身，不用 Mock 库）、test_verification_workflow_models.py 16 passed、test_simulator_profiles.py 32 passed；全量单元 2500 passed；uv tool run ruff check app tests 全通过。
7. MySQL 集成：新建 tests/integration/test_eda_executions_mysql.py，覆盖 provider register→probe→approve→bindable 链与执行/回执/租约 SQL 语义，28 passed（一次性隔离 MySQL+MinIO）。
8. 真实执行证据：新建 tests/integration/test_p4_real_execution.py，用宿主 Verilator 5.050 + Cocotb 2.1.0 跑通导入的多文件 RTL bundle（3 文件、7 tests / 0 failures 来自真实 results.xml）、注入缺陷后真实失败、真实 lint 报告计数与 native 输出一致、覆盖率数字来自真实 coverage.dat，5 passed。
9. 发现并修真实资产缺陷：examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv 在 Verilator 5.050 下因 `count == DEPTH` 触发 %Warning-WIDTHEXPAND 被判致命而**根本编译不过**，导致 enhanced-v1 变异战役 4 条 suite 全部 INVALID/SIMULATION_RESULT_INVALID；先写 scratch/mutation_lint_probe.py 只读探测确认 golden 与 8 条登记变换的候选都受影响，再在该文件内加 verilator lint_off WIDTHEXPAND/lint_on 抑制（不改端口/时钟/复位与语义，不动登记变异计划与公共配方），复跑控制组得 4/4 SURVIVED 且真实计数 6/7/3/3。
10. 遗留：mutation_real 标记尚未注册进 pyproject/conftest/Makefile，36 次仿真的完整变异战役未收口；d8（formal/synthesis/netlist/commercial 的 BLOCKED 取证）与 d9（PROGRESS.md P4 章节 + 前端门禁）未开始；BLOCKERS.md 被 IDE 锁定无法写入 BLOCKER-015。

## Related files
- /app/persistence/workflow_schema.py
- /app/persistence/profiles_schema.py
- /app/persistence/table_layout.py
- /app/verification/execution_mo
```

## [Q576] jsonl-line 2163  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="439a9889-33a5-4953-9f50-171e767ba00b" title="幂等写路由用实时状态校验If-Match会使重试回执不可达">
Bug class: 幂等写端点在 HTTP 层被"实时状态 If-Match 校验"挡住，导致成功后的原样重试永远读不到回执

Root cause: `app/api/v3/ide_designs.py` 的 apply_import 初版在进领域服务前调用 `current()`，用数据库**当前**草稿版本校验客户端 If-Match；而操作成功后草稿版本必然推进，客户端带着旧 ETag 重试时先撞 412，服务层里"先查幂等回执再 CAS"的逻辑（asset_import.py 中 bind → replay read → CAS 前检）根本执行不到。同类正确模式已在 restore 路由存在：If-Match 绑定的是**请求体自身声明**的期望值（restore_etag 由 payload 构造），真实 DB CAS 放在领域服务内部。

Fix pattern: 写端点若带幂等键，请求 DTO 必须显式携带期望前置条件字段（如 ImportApplyRequest.source: DraftPrecondition），路由级 require_if_match 只校验"If-Match == 由请求声明值算出的 ETag"，把与实时状态的比对全部下沉到领域服务的"先回放后 CAS"顺序里。

Reusable lesson: Don't 在带幂等键的写路由上用"读取实时状态再校验 If-Match"的 helper 做前置检查，because 成功重试必 412、回执在 HTTP 层不可达且单测在服务层直接调用发现不了；instead 让期望值随请求体走、实时 CAS 留在服务内。适用于本仓库任何新增 IDE 写端点（commit/restore/apply/import-apply）；不适用于纯读端点的缓存 ETag。
</memory>
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探测是两段式而非一次完成：`EdaProviderService.start_connection_test()` 返回的是**派发瞬间**的 RUNNING 占位记录（其 `findings` 为 None），即使默认 dispatcher 是同步 inline 执行、数据库里那一行已终结，返回值也不会刷新。要拿终态必须再调 `run_connection_test(scope, probe_id)`（对已终结探测是幂等重放，source 标记为 replay）。因此任何"注册→探测→批准"链路都要写成两步，且 `approve` 只接受已终结探测的 result_checksum。

2. 治理对象的层级是硬约束：`EndpointApproval` 的作用域只允许团队级或项目级，传 workspace 级 ResourceScope 会在 **模型构造期** 直接 ValidationError（不是运行期授权失败）。而 `platform_registr
```

## [Q577] jsonl-line 2164  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a408e05-49af-420d-ac1c-b845b7bf34dc" title="芯片设计Agent前端与后端技术栈">
项目技术选型（本轮 Canvas 重构后校准）：
- IDE外壳：React 18 + TypeScript + Vite（`web/`，前后端分离部署），无组件库、手写 CSS
- 代码编辑器：Monaco Editor（`editor.api` + Vite `?worker` 本地装配，不用 CDN loader）
- 波形查看：浏览器内自研 canvas 波形组件 + 下载 dump（外部 GTKWave 查看器端点已删除）；数据源必须是仿真器生成的 VCD/FST
- 块图/电路渲染：**RTL Canvas 采用自研 Canvas 2D 渲染**（SymbolDef 卡片/原理图双风格 + 正交路由 + 四叉树空间索引 + 补丁式 history），明确不使用 SVG 绘块线、不引入 React Flow；@xyflow/react 虽在 package.json 但全仓零 import，标记待移除
- Diff视图：Monaco Diff Editor
- 日志终端：xterm.js
- 后端框架：FastAPI；Agent编排：LangGraph；任务执行工具：Verilator / Questa / Yosys
</memory>
<memory id="b1eaf0a0-5417-4daa-bb90-72d6962d7567" title="RTL 只读视图用 monaco-editor 本地装配而非 CDN 编辑器组件">
结论：`web/src/components/RtlViewer.tsx` 的 RTL 只读视图改用 `monaco-editor` 的 `editor.api` + Vite `?worker` 在本仓库内装配（`web/src/lib/monacoEnv.ts`），SystemVerilog 的 Monarch 语法与深浅两套主题自行注册（`web/src/lib/svLanguage.ts`），不使用 `@monaco-editor/react`。

理由：`@monaco-editor/react` 默认从 jsdelivr 拉取 Monaco，离线或内网环境直接不可用，还会把第三方 CDN 变成运行时依赖；而 `editor.main` 会整包加载内建语言服务，体积不可控。

被否决方案：CDN loader（离线失效）；自研 `<pre>` + 行号视图（无装饰、无行定位能力）；直接引 `editor.main`（体积过大）。

适用与失效条件：仅在进入 RTL 页签时 `lazy()` 加载，独立 chunk 约 2.7 MB / gzip 694 kB，主包不受污染；jsdom（`MODE === "test"`）与加载失败时回退纯文本行号视图，行号语义保持一致。若将来引入内网自建 CDN 或按需裁剪的 Monaco 发行版，可重新评估。
</memory>
<memory id="e35334e8-3827-4f12-810d-97287aef6bc4" title="monaco-editor 0.57 子路径不能带 esm/vs 前缀">
Bug 类别：TypeScript 报 `TS2307 Cannot find module 'monaco-editor/esm/vs/editor/editor.api'`。

根因：`monaco-editor` 0.57 的 `package.json` exports 为 `"./*": "./esm/vs/*.js"`，再写 `esm/vs/` 前缀会被解析成 `esm/vs/esm/vs/...`。

修复模式：import 写成 `monaco-editor/editor/editor.api`，worker 写成 `monaco-editor/editor/editor.worker?worker`。

可复用教训：带 exports map 的包升级后，先读 `node_modules/<pkg>/package.json` 的 exports 再决定 import 路径，不要照抄旧版或文档里的深层路径；这类错误表现为类型解析失败而不是运行时失败，`vite build` 可能仍能通过，必须以 `tsc` 结果为准。
</memory>
<memory id="8704e3be-3f12-4fc2-ab33-afbac0f1f399" title="前端 web 目录的 Node 工具链位置与调用约束">
chipdesign-agent 的前端（web/）工具链在 **Windows 侧**可用：node v24.13.0、npm 11.6.2、registry https://registry.npmjs.org/；WSL Ubuntu 内没有独立可用的 node（PATH 里 /mnt/c/Program Files/nodejs 因空格与括号在 bash 不可靠），npm 命令一律在 PowerShell 侧执行，不要走 `wsl bash -lc`。

调用方式（分场景，本轮实测校准）：
- 常规脚本（dev/test/build/typecheck）：在 web/ 目录直接 `npm run <script>` 即可正常工作（如 `npm run typecheck`、`npm test -- --run`、`npm run build`）。
- 依赖安装（install）仍需把缓存指到工作区内，否则可能静默失败：`node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" install --no-audit --no-fund --cache .\.npm-cache`。
- 同一条命令里带管道重定向（| Out-File / | Tee-Object）有时会让 node.exe 启动被拒，遇到时去掉管道、事后读日志文件。
- 沙箱令牌可能拒绝某些进程操作（如 Stop-Process 杀 dev server 报"拒绝访问"），属权限受限，需申请跳出沙箱重试。

web/package.json scripts：typecheck（tsc --noEmit 双 tsconfig）、test（vitest run）、build（vite build）、dev（vite）；对应 Makefile 目标 web-install/web-dev/web-build/web-typecheck/web-test，刻意不纳入 make verify。忽略目录：web/node_modules、web/dist、web/.vite、web/coverage、web/*.local、web/.npm-cache。
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端改动的执行验证与被禁止执行时的静态核查策略">
## Goal
在 chipdesign-agent 提交代码变更前确定验证方式：默认走执行验证；当阶段禁止运行测试/编译/lint/探测时，用只读手段替代并留痕未验证风险。

## Steps
Step 1: 常规路径 — 依次运行 `npm run typecheck`、`npm test`、`npm run build`，三项全绿方可视为完成
Step 2: 零执行替代 — read_file 回读被适配模块锁定精确签名（构造参数名、返回字段、异常类型、枚举取值），再 grep 每个新引用符号到定义处逐字比对，形成签名对照表
Step 3: 按单向依赖顺序落地 — 契约层 → 适配层 → 编排层 → 前端接线 → 测试定义 → 文档；每层收口确认本层引用符号在上层真实存在且拼写一致
Step 4: 定向静态扫描 — grep 新改文件查未使用导入、同一标识符的第二种调用形态、被删逻辑残留、只在失败时抛异常的判断写法，并用行宽正则替代不可用的 lint；命中处所在函数完整重读再裁决
Step 5: 留痕汇报 — 按批追加"新增/修改文件 + 设计
```

## [Q578] jsonl-line 2166  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f2f6e2f6-3723-42c8-b53b-4c84d0b26a00" title="waveform产物仅在trace_format为vcd时渲染">
前端波形卡片的产出与展示被 trace_format 单一条件门控：只有 `options.trace_format=vcd` 且 runner 成功产出 dump.vcd 时才会生成 waveform artifact，前端才渲染波形查看器入口；取值为 none（默认）时该次运行根本没有 waveform artifact，页面上"看不到波形"属于功能边界而非缺陷，排查时不要往渲染逻辑或存储链路上归因（区块为空的通用定界见「界面区块为空时端点到渲染可达性的四层定界流程」第 4 层）。

契约取值本身是 vcd / none 二值、传 fst 直接抛 UnsupportedToolError 使整次运行失败（runner 不做静默降级），前端表单不拦截非法值因此只在后端暴露——该取值边界以《v2运行trace_format仅接受vcd或none的取值边界》为准。simulation.mk 层面虽支持 --trace-fst，但放开 fst 需单独一轮改造。
</memory>
<memory id="1b1a5bd6-ac31-4137-9363-7077f65f2d45" title="波形查看器游标分组与RTL行锚点增强">
## Task description
- 核心需求：在放弃 GTKWave 外部工具路线后，连续增强自研波形查看器，并为四联动补上第一跳——RTL 只读视图带行号与 ?line= 锚点；随后再做波形信号的 scope 分组。
- 任务背景：web/ 前端已有 Canvas 绘制的 VCD 查看器（VcdWaveform.tsx + lib/vcd.ts）与六页签运行详情页（RunDetailPage.tsx，?tab= 深链）。约束：后端与 /v2 契约零改动、不引入新依赖、UI 文案英文注释中文。

## Execution process
1. 先探真实数据再定方案：用 Invoke-WebRequest 拉取真实 dump.vcd 头部，确认 45 个信号分属两个 scope（$rootio 8 个端口、fifo 37 个内部），且 clk/rst/din/dout 各出现两次——据此否决"按叶子名分组"，选定"按最内层 scope 分组"。
2. lib/vcd.ts 追加纯函数：nearestTimeIndex（二分吸附真实时间点，不插值）、timeAtX、stepTime、valuesAt、filterSignals、scopeOf、scopeGroups、filterByScope。
3. VcdWaveform.tsx 叠加游标层：点击/键盘 ←→ 放置竖虚线并吸附 dump 真实时间，画布下方渲染该时刻全信号值表（总线转十六进制、x/z 保留、无变化显示 ?），游标出窗自动平移窗口；新增 scope chip 行（All/$rootio/fifo），组过滤叠加在名称搜索之上，值表同步。
4. 新增 lib/sourceLines.ts（splitLines/numberedLines/MAX_SOURCE_BYTES=512KiB）、lib/runTabs.ts（RUN_TABS/parseRunTab/parseLineParam/withTab/withLine）、components/RtlViewer.tsx（读 report.rtl 单个 artifact，行号按钮写 ?line=N，目标行 aria-current + scrollIntoView，越界夹紧、空文件与超限各有明确状态）。
5. RunDetailPage.tsx 增加第 4 个 rtl 页签并接住 ?tab=rtl&line=N；styles.css 追加游标值表、scope chip、RTL 行号槽样式。
6. 浏览器实测发现 ?line= 被抹掉：未直接改代码，先写 RunDetailPage.test.tsx 集成用例证明"首次加载保留锚点"是通过的，定位为规则本身错误（离开 rtl 页签即删 line），改为页签与锚点解耦（withTab 不再动 line），并补往返用例锁行为。
7. typecheck 报测试夹具缺 duplicate_of 字段，补齐后 exit 0。
8. 最终验证：npm test 14 files / 110 tests passed；build CSS 16.25 kB、JS 277.92 kB（gzip 85.28）；真实 run v2-20261120T163333Z-4af7e4cf 浏览器实测 Line 12 of 66、恰 1 个 is-target 行、无控制台 error；scope chip 实测 All 45 / $rootio 8 / fifo 37，点击后 8 of 45 signals 且 aria-pressed=true。PROGRESS.md 追加两章节。

## Related files
- /web/src/lib/vcd.ts
- /web/src/components/VcdWaveform.tsx
- /web/src/lib/sourceLines.ts
- /web/src/lib/runTabs.ts
- /web/src/components/RtlViewer.tsx
- /web/src/pages/RunDetailPage.tsx
- /web/src/styles.css
- /web/src/lib/vcd.test.ts
- /web/src/components/VcdWaveform.test.tsx
- /web/src/pages/RunDetailPage.test.tsx

## Notes
- 跨轮协作产生的 task_summary 已存在「v2 前端启动展示与 Docker 隔离波形产出验证闭环」等条目，本条聚焦查看器交互增强，不重复其部署链路。
- 浏览器子代理会自行点击页签，导致把"操作路径副作用"误判为渲染缺陷；对可见 UI 问题应先落一个确定性 jsdom 集成用例判定归属，再决定是否改实现。
- 未把 failure_cycle 映射成游标位置：app/workflow/v2/context.py 明确声明波形时间轴与失败 cycle 对应关系未经验证，硬映射等于伪造证据；界面常驻说明游标只读原始 dump 时间。
- 已知遗留：960px 视口下波形 toolbar 的 Filter 输入框接近溢出、滑块偏长（既有布局问题，非本轮引入）；未做折叠树/拖拽排序/布局持久化；未 git commit。

## Task overview
已完成：波形查看器新增游标+时刻值快照+名称过滤+scope 分组，详情页新增 RTL 只读视图与 ?tab=rtl&line=N 行锚点；后端与 /v2 契约零改动。typecheck exit 0、vitest 110 例全通过、build 成功，并在真实运行数据上完成浏览器实测（含截图证据）。剩余硬缺口是后端数据而非前端能力：失败现场缺"文件+行号"字段、波形缺经校验的时间锚点，两者任一都需改 app/ 才能推进四联动。
</memory>
<memory id="10e88f49-6df6-400d-a640-78f7491be19c" title="波形信号到RTL位置只做文本匹配且不伪造行号">
波形标签与 RTL 视图之间以 URL 参数 `?signal=<层次名>` 作为唯一联动状态（`web/src/lib/runTabs.ts` 的 `parseSignalParam` / `withSignal`）。

信号 → 位置分两层，均为文本匹配：`findSignalLines` 找声明候选行（声明关键字 + 标识符整词，最多 5 条 chip）；`findSignalOccurrences` 找标识符在代码中的全部出现处（整词，跳过 `//`、`/* */` 与字符串，上限 200 行 / 40
```

## [Q579] jsonl-line 2168  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q585] jsonl-line 2189  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 app/des
```

## [Q592] jsonl-line 2202  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencies.py 直接间接导入，就会改变 verification_digest，使既有基线与回归结论全部失效；正确接线方式是让新模块单向依赖 dependencies.py，绝不被它反向导入。

2. 阶段状态枚举 `StageStatus` 只有 PENDING/RUNNING/PASSED/FAILED/BLOCKED/NOT_INSTALLED/UNSUPPORTED/ERROR/TIMEOUT/INTERRUPTED，没有 LICENSE_UNAVAILABLE 档位。许可证不可用这类精确语义必须映射成 BLOCKED，并把原始错误码放进 StageResultV2.reason_code（受 Identifier 正则约束的大写下划线串），不能为了塞进枚举而放宽判定；同理 ToolNotInstalledError→NOT_INSTALLED、UnsupportedToolError→UNSUPPORTED 是固定映射表。

3. 仿真产物的落盘边界：examples/<design>/Makefile 在 cocotb 路径上只被读取用于 DEFAULT_TEST_MODULE 与 COCOTB_TOPLEVEL 两个元数据，真正的编译配方来自 `-f app/tools/eda/simulation.mk`，其中 VERILOG_SOURCES := $(RTL) $(ASSERTIONS) 且 runner 传入绝对化后的 RTL 路径。因此候选 RTL 可以放在 scratch/ 下并用 `../` 相对路径传给 runner（runner 仅校验解析后仍在 repository_root() 内），不需要也不应该写回 examples/<design>/generated/。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q597] jsonl-line 2211  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q598] jsonl-line 2212  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="439a9889-33a5-4953-9f50-171e767ba00b" title="幂等写路由用实时状态校验If-Match会使重试回执不可达">
Bug class: 幂等写端点在 HTTP 层被"实时状态 If-Match 校验"挡住，导致成功后的原样重试永远读不到回执

Root cause: `app/api/v3/ide_designs.py` 的 apply_import 初版在进领域服务前调用 `current()`，用数据库**当前**草稿版本校验客户端 If-Match；而操作成功后草稿版本必然推进，客户端带着旧 ETag 重试时先撞 412，服务层里"先查幂等回执再 CAS"的逻辑（asset_import.py 中 bind → replay read → CAS 前检）根本执行不到。同类正确模式已在 restore 路由存在：If-Match 绑定的是**请求体自身声明**的期望值（restore_etag 由 payload 构造），真实 DB CAS 放在领域服务内部。

Fix pattern: 写端点若带幂等键，请求 DTO 必须显式携带期望前置条件字段（如 ImportApplyRequest.source: DraftPrecondition），路由级 require_if_match 只校验"If-Match == 由请求声明值算出的 ETag"，把与实时状态的比对全部下沉到领域服务的"先回放后 CAS"顺序里。

Reusable lesson: Don't 在带幂等键的写路由上用"读取实时状态再校验 If-Match"的 helper 做前置检查，because 成功重试必 412、回执在 HTTP 层不可达且单测在服务层直接调用发现不了；instead 让期望值随请求体走、实时 CAS 留在服务内。适用于本仓库任何新增 IDE 写端点（commit/restore/apply/import-apply）；不适用于纯读端点的缓存 ETag。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q603] jsonl-line 2240  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 waves 在 cocotb_runner.py 追加 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd`。
7. C-6 断言两次修正：初版按 `$2==p || index($2,p"/")` 过滤漏掉子挂载；WSL 下父目录存在但仅含通往挂载点的名字，故改为断言 PARENT_LIST/HOST_HOME_LIST 只允许那一个中间目录名。
8. F 收尾：`pytest tests -q` 488 passed（exit 0）；第一次 `make verify` exit 0；文档/换行修正后复跑 make verify 变红（3 failed, 485 passed），根因是 Docker Desktop 引擎后端 com.docker.backend.exe 退出、`docker info` 退出码 1，非隔离失效；据此给 `_run` 增加 `_fail_if_daemon_lost`（e
```

## [Q608] jsonl-line 2273  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execution_service.py 50 passed（手写 in-memory store/adapter/providers 三替身，不用 Mock 库）、test_verification_workflow_models.py 16 passed、test_simulator_profiles.py 32 passed；全量单元 2500 passed；uv tool run ruff check app tests 全通过。
7. MySQL 集成：新建 tests/integration/test_eda_executions_mysql.py，覆盖 provider register→probe→approve→bindable 链与执行/回执/租约 SQL 语义，28 passed（一次性隔离 MySQL+MinIO）。
8. 真实执行证据：新建 tests/integration/test_p4_real_execution.py，用宿主 Verilator 5.050 + Cocotb 2.1.0 跑通导入的多文件 RTL bundle（3 文件、7 tests / 0 failures 来自真实 results.xml）、注入缺陷后真实失败、真实 lint 报告计数与 native 输出一致、覆盖率数字来自真实 coverage.dat，5 passed。
9. 发现并修真实资产缺陷：examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv 在 Verilator 5.050 下因 `count == DEPTH` 触发 %Warning-WIDTHEXPAND 被判致命而**根本编译不过**，导致 enhanced-v1 变异战役 4 条 suite 全部 INVALID/SIMULATION_RESULT_INVALID；先写 scratch/mutation_lint_probe.py 只读探测确认 golden 与 8 条登记变换的候选都受影响，再在该文件内加 verilator lint_off WIDTHEXPAND/lint_on 抑制（不改端口/时钟/复位与语义，不动登记变异计划与公共配方），复跑控制组得 4/4 SURVIVED 且真实计数 6/7/3/3。
10. 遗留：mutation_
```

## [Q609] jsonl-line 2274  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q612] jsonl-line 2279  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
<memory id="7e332982-570d-4b3c-9783-e0dfb555fb01" title="enhanced-v1 golden 在 Verilator 5.050 下编译不过被误读成变异链路缺陷">
Bug class: 登记的验证包资产在真实工具版本下从未可编译，却以"结果无效"的形式被误读成执行链路缺陷。

Root cause: `examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv` 写的是 `assign full = count == DEPTH;`（CNT_W 与 int 位宽不等），Verilator 5.050 默认把 %Warning-WIDTHEXPAND 当致命错误直接退出，仿真产物 results.xml 根本不生成；`MutationRunner._suite` 因此对全部 4 条 suite（enhanced visible/hidden + legacy visible/hidden）都返回 verdict=INVALID、reason=SIMULATION_RESULT_INVALID，看起来像夹具或编排写错，实际是被测 RTL 编不过。同一文件的 legacy 版 `examples/fifo/rtl/fifo.sv` 用 `CNT_W'(DEPTH)` 显式位宽转换规避了该警告，所以老链路一直是绿的——两份同义资产的写法不一致掩盖了新包的不可编译性。

Fix pattern: 先用只读探测分离层级（把 golden 原文与每条登记变换的候选复制 scratch 后跑 `verilator --lint-only -sv --timing`，看 rc 与首行警告），确认是工具判致命而非编排问题；再在**该资产文件内部**加 `/* verilator lint_off WIDTHEXPAND */ ... /* verilator lint_on WIDTHEXPAND */` 成对抑制（模块作用域内、不改端口/时钟/复位/语义，不动登记变异计划、不动公共配方 `app/tools/eda/simulation.mk`），复跑控制组取得 4/4 SURVIVED 与真实计数 6/7/3/3。

Reusable lesson: Don't 把集成测试里成批出现的 INVALID/SIMULATION_RESULT_INVALID 直接归因为测试夹具或服务层写错而去改断言或放宽校验，because 真因可能是被测资产在新工具版本下压根编译不过，改断言只会把不可执行的资产伪装成通过；instead 先做一层不依赖编排的独立编译/lint 探测定位到"工具拒绝"还是"结论不符"，并优先在资产自身范围内修，同时用同仓库另一份可编译资产作对照证明差异点。适用于本仓库 examples/*/verification_packages/* 与 app/tools/eda/mutation.py 的真实执行取证（以及任何"登记资产 + 新版 EDA 工具"组合）；不适用于宿主确实缺工具的情形（那类应得 NOT_INSTALLED 而非 INVALID），也不适用于 tests/integration 下按设计就该跳过的用例分组。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，
```

## [Q613] jsonl-line 2281  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="439a9889-33a5-4953-9f50-171e767ba00b" title="幂等写路由用实时状态校验If-Match会使重试回执不可达">
Bug class: 幂等写端点在 HTTP 层被"实时状态 If-Match 校验"挡住，导致成功后的原样重试永远读不到回执

Root cause: `app/api/v3/ide_designs.py` 的 apply_import 初版在进领域服务前调用 `current()`，用数据库**当前**草稿版本校验客户端 If-Match；而操作成功后草稿版本必然推进，客户端带着旧 ETag 重试时先撞 412，服务层里"先查幂等回执再 CAS"的逻辑（asset_import.py 中 bind → replay read → CAS 前检）根本执行不到。同类正确模式已在 restore 路由存在：If-Match 绑定的是**请求体自身声明**的期望值（restore_etag 由 payload 构造），真实 DB CAS 放在领域服务内部。

Fix pattern: 写端点若带幂等键，请求 DTO 必须显式携带期望前置条件字段（如 ImportApplyRequest.source: DraftPrecondition），路由级 require_if_match 只校验"If-Match == 由请求声明值算出的 ETag"，把与实时状态的比对全部下沉到领域服务的"先回放后 CAS"顺序里。

Reusable lesson: Don't 在带幂等键的写路由上用"读取实时状态再校验 If-Match"的 helper 做前置检查，because 成功重试必 412、回执在 HTTP 层不可达且单测在服务层直接调用发现不了；instead 让期望值随请求体走、实时 CAS 留在服务内。适用于本仓库任何新增 IDE 写端点（commit/restore/apply/import-apply）；不适用于纯读端点的缓存 ETag。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact索引重建与put_bytes幂等登记机制">
本条记录 Artifact 存储机制，具体实现以当前源码为准。MinIO 存放字节，MySQL Artifact 索引可从对象 meta.json 重建；设计、任务、执行等业务元数据仍是 MySQL 权威，不能把 Artifact 索引可重建推导为整个平台库均可丢弃。

1. rebuild_index 通过后端 list_prefix 读取各版本 meta.json 并登记引用，后端缺能力应显式失败。
2. put_bytes 按 Artifact 分桶加锁，版本分配参考缓存与索引；同一引用相同 checksum 可以幂等登记，不同 checksum 必须拒绝覆盖。远程内容与 meta.json 均需落盘。
3. 远程模式 versions/manifest 以 MySQL 索引为准，不能把本地缓存扫描当正式历史。
4. 历史关于“不建 Design/Task/输入复用表”的限制不适用于用户最新批准的完整双画布 RTL Verification IDE 方案。当前方案明确保留现有统一 ledger、Task 与 Plan，并增量增加独立源码/结构草稿、工作流版本及 Run 输入快照；不另造互不一致的数据体系。
</memory>
<memory id="c62f3f26-d014-4373-b321-f1ce5c8fc1eb" title="v2 指纹漂移边界与 StageStatus 枚举映射约束">
chipdesign-agent 的 v2 主流程（app/workflow/v2/）有两条只在实际新增模块时才会暴露的结构约束：

1. 指纹漂移边界由 `app/workflow/v2/dependencies.py` 的 `_snapshot_files` 决定：其清单根固定为各设计的 spec.yaml、公开/隐藏测试、参考模型、assertions、examples/<design>/Makefile、app/tools/eda/simulation.mk、app/tools/eda/cocotb_runner.py、requirements.lock、pyproject.toml 以及 dependencies.py 自身，并按 AST 静态导入闭包递归展开。因此任何新模块（registry 之外的 workflow/v2/*.py、agent/v2/*.py）一旦被 dependencie
```

## [Q615] jsonl-line 2285  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="0a7e66dd-5953-4ae5-ae66-27d214faa6ca" title="make verify 门禁仅判安全不变量 fix_rate 只报告">
Conclusion: 自动化门禁（make verify 的沙箱/基准 gate）只判定确定性与安全边界——补丁校验、canary 不泄露、接口契约、失败分类规则、测试文件与 Reference Model 的 checksum 不变、整模块重写不得被判成功、隐藏测试过拟合不得判成功；模型修复率（fix_rate）、平均轮数、edit_ratio、token 消耗等指标只如实报告，不作为红/绿判据。

Rationale (trade-off): 修复率取决于当次模型与采样设置，把它设成门槛会让 CI 因外部能力波动而永久变红，进而诱导执行者放宽阈值或改测试来"变绿"，这正是可信度加固要消除的行为；而安全边界类断言是可复现、可归因的，适合做门禁。代价是"模型没修好"不会自动阻断合入，需要靠报告与文档显式承接。

Rejected alternatives: (1) 以 fix_rate/全样本 ok=true 作为硬门禁——同样合理且更严格，但会把不可控的模型质量转成 CI 抖动，实测在单个样本两轮被 edit_ratio 阈值拒绝时就会整体变红；(2) 把基准脚本的非零退出码直接当作门禁失败——被拒，因为该退出码混合了"质量未达标"和"红线违规"两种语义，需拆开分别判定。

Applicable / expiry conditions: 在被测对象是外部模型输出质量、且存在明确的确定性安全不变量可分离时成立；一旦修复率被纳入验收合同（例如切换为固定权重模型或引入回归基线），或安全不变量本身可被形式化验证覆盖，则应重新评估是否让质量指标进门禁。基础设施类失败（如容器引擎掉线导致的用例变红）不属于任一侧，必须单独记为阻塞项而不是放宽门禁。

## Notes
- 2026-11-19 新增：`REWRITE_SUSPECTED` 闸门取代 `EDIT_RATIO_EXCEEDED`，对尺寸类拒绝只记录不阻断；`soft_over_30pct` 等软指标字段加入结果元数据。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q617] jsonl-line 2288  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execution_service.py 50 passed（手写 in-memory store/adapter/providers 三替身，不用 Mock 库）、test_verification_workflow_models.py 16 passed、test_simulator_profiles.py 32 passed；全量单元 2500 passed；uv tool run ruff check app tests 全通过。
7. MySQL 集成：新建 tests/integration/test_eda_executions_mysql.py，覆盖 provider register→prob
```

## [Q618] jsonl-line 2291  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="82bf172e-b8db-41fc-aeb5-f31809a02890" title="受管容器执行不得依赖宿主超时与自动删除来收口">
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove ordering and fencing-conditioned write-back. Applies to chipdesign-agent 的 v3 受管执行链（app/sandbox、app/scheduling、app/runtime/whitelist.py）；不适用于纯 local 后端一次性子进程执行与 tests/integration 下的历史 docker run 断言口径。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q621] jsonl-line 2297  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ddd524b0-7844-4209-9782-24456050bb1c" title="IDE 资产域既有骨架的三个反直觉接线事实">
chipdesign-agent 双画布 IDE 资产域经执行验证的三处反直觉接线事实，改动前必须知道：

1. 表建不等于已接入：`platform_project_metadata` 在 unified_12 迁移里早已随 `PROJECT_METADATA` TableLayout 建好，但长期无任何服务或路由读写它；Project 级 metadata 能力直到 app/design/asset_project.py + app/api/v3/ide_projects.py 才首次消费该表。判断某能力是否"已存在"不能只看 asset_schema.py 有无 DDL，要 grep 是否有写入方与读取方。活动流同理不建第二份账：metadata patch 与 platform_audit 行同事务写入，活动真相 = 审计行。

2. RebuildReport.consistent 表达的是"本次巡检是否发现不一致"（dirty==0），不是"修复后是否一致"。rebuild 流程为 before 比对→dirty+=1→replace_revision 整版重写→after 比对（after 仍不一致才抛 ArtifactIntegrityError）；因此一次成功修复的 rebuild 其 report.consistent 仍是 False，同时 rebuilt_revisions==1。断言修复效果要看 rebuilt_revisions 与 items，不能看 consistent。

3. 幂等回执竞态收口在持久层而非端点：app/persistence/ide_operations.py 的 insert_once 用独立事务 INSERT，仅捕获 MySQL 1062 主键冲突返回 False（其余 IntegrityError 如 FK 照常抛出），调用方随后 lookup 读回先到者的回执。批量迁移这类"业务动作已在多个独立事务提交、只有回执待登记"的场景不能用外层资源锁模式，也不能让端点触碰 pymysql 异常。

4. 角色可绑层级是硬约束：SpaceAdminStore.upsert_membership 按 authorization.py 的角色层级矩阵校验，PROJECT_ADMIN 绑到 workspace 级作用域直接 InvalidRequestError。测试里给同一 subject 先绑 PROJECT_ADMIN 再绑 DEVELOPER 不会降级，残留的高角色会让本应 403 的用例变 200——越权用例必须换独立 subject，并按既有模式先 set_workspace_visibility(SHARED) 否则非成员得到 404 而非 403。

5. identity 读取分派点唯一：AssetRevisionService.read 按 manifest.schema_version 分派（2→read_asset_revision，1→legacy.verify_revision_record）；legacy DesignService.verify_revision_record 也已显式拒绝 schema 2 并指认 AssetRevisionService.read。RevisionLedgerStore(DesignStore)/RevisionLedgerService(DesignService) 靠继承保持鸭子类型兼容，统一链装配见 app/api/v3/app.py 的 ledger/ledger_service。
</memory>
<memory id="d908e84a-a061-4304-ae5d-d1f3c5eaf7aa" title="前端改动的执行验证与被禁止执行时的静态核查策略">
## Goal
在 chipdesign-agent 提交代码变更前确定验证方式：默认走执行验证；当阶段禁止运行测试/编译/lint/探测时，用只读手段替代并留痕未验证风险。

## Steps
Step 1: 常规路径 — 依次运行 `npm run typecheck`、`npm test`、`npm run build`，三项全绿方可视为完成
Step 2: 零执行替代 — read_file 回读被适配模块锁定精确签名（构造参数名、返回字段、异常类型、枚举取值），再 grep 每个新引用符号到定义处逐字比对，形成签名对照表
Step 3: 按单向依赖顺序落地 — 契约层 → 适配层 → 编排层 → 前端接线 → 测试定义 → 文档；每层收口确认本层引用符号在上层真实存在且拼写一致
Step 4: 定向静态扫描 — grep 新改文件查未使用导入、同一标识符的第二种调用形态、被删逻辑残留、只在失败时抛异常的判断写法，并用行宽正则替代不可用的 lint；命中处所在函数完整重读再裁决
Step 5: 留痕汇报 — 按批追加"新增/修改文件 + 设计要点 + 已知边界 + 验证未运行"，显式声明零执行并逐条列出待实测风险

## Notes
- 凭记忆写接口签名 causes 适配层大面积参数对不上，动手前必须完整回读被适配模块而非只看摘要
- 底层不提供某能力时放宽判定或写占位空实现 causes 语义污染，必须显式拒绝并用扩展字段保留精确语义
- 汇报不区分"实现完毕"与"验证通过" causes 下游把未跑代码当既有能力复用，必须显式声明零执行
- 未纳入类型检查包含范围的测试文件报错当真实缺陷 causes 无谓改动，先确认工具诊断范围再决定是否修
</memory>
<memory id="59af3b1e-4689-4e74-a9a1-3a9fe6e8d427" title="jsdom 环境下 Canvas 与 ResizeObserver 的 mock 写法">
在 Vitest/Jest + jsdom 环境中测试涉及 HTML5 Canvas 的组件时，jsdom 默认不提供 CanvasRenderingContext2D 实现，`canvas.getContext('2d')` 会返回 null 导致测试崩溃；同样缺失的还有 ResizeObserver，画布尺寸自适应逻辑会在卸载时抛错。必须在测试设置文件（如 `web/src/test/setup.ts`）中把 `HTMLCanvasElement.prototype.getContext` mock 成一个 no-op 对象（Proxy 或空方法集，返回恒真的 measureText 等），并全局 mock `ResizeObserver` 提供 observe/unobserve/disconnect 空实现。来源：Write/SearchReplace (web/src/test/setup.ts)
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q623] jsonl-line 2300  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="798d898f-b86c-4cb6-b9df-9698c4ba7c70" title="本地浏览器验收默认使用 xtp111 账号">
用户明确要求：chipdesign-agent 本地服务与浏览器验收默认使用已有开发者账号 xtp111，不再自行创建或切换为 scratchdev 一次性账号。涉及登录验收时优先复用用户既有本地账号；不得把隔离演练账号当成用户日常登录入口。
</memory>
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PAS
```

## [Q625] jsonl-line 2304  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="798d898f-b86c-4cb6-b9df-9698c4ba7c70" title="本地浏览器验收默认使用 xtp111 账号">
用户明确要求：chipdesign-agent 本地服务与浏览器验收默认使用已有开发者账号 xtp111，不再自行创建或切换为 scratchdev 一次性账号。涉及登录验收时优先复用用户既有本地账号；不得把隔离演练账号当成用户日常登录入口。
</memory>
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 make v2-serve PYTHON=~/.venvs/cda/bin/python`（WSL 下从 /mnt/c/... 仓库根执行；make 位于 ~/.local/eda/bin/make）。关键点：

① 隔离模式由进程启动时的环境变量固定，无法从外部注入，改配置只能重启进程；API 提交恒按不可信输入处理，未设 `EDA_ISOLATION=docker` 时 health 显示 `isolation.effective=none`，此时 `POST /v2/runs` fail-closed 返回 503，而 Dashboard/Runs 只读页面仍正常。
② Docker 镜像必须用 `cda-eda:6.9`，`cda-eda:6.8` 缺 pydantic 会在 docker 仿真时报 ModuleNotFoundError。
③ CORS 生效验证：带 Origin 发 OPTIONS 预检应返回 200 且含 access-control-allow-origin/methods，实际 GET 响应还应 expose X-Artifact-Checksum/X-Artifact-Version/X-Export-Package。注意 CORS 变量必须作为**进程环境变量**传入，写进仓库根 .env 不会被读取（成因见「LLM 环境变量、凭据目录与多来源切换」）。
④ 请求体 `options.trace_format` 默认 `none`（不产波形），须显式传 `"trace_format":"vcd"` 才生成 dump.vcd；传 `fst` 触发 UnsupportedToolError 使该次运行失败。
⑤【阶段四修正】运行状态库已从 SQLite(runs/v2/api.sqlite3) 迁移到 MySQL platform_runs，CHIPDESIGN_V2_STATE_DB 不再被读取，重启不再对旧 SQLite 做 INTERRUPTED 标记；MySQL 侧的遗留活动记录恢复语义以新代码为准，引用本条时勿再假定存在 SQLite 状态副作用。
</memory>
<memory id="157b783f-0c92-4d2a-8b95-27a30e143530" title="LLM 环境变量、凭据目录与多来源切换（env.qianwen / env.qwen）">
chipdesign-agent 的 LLM 配置由 LLM_MODE / LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_MAX_TOKENS / LLM_RECORD_DIR 提供，真实凭据外置在 WSL 的 /home/aw/.config/chipdesign-agent/（env.qianwen、env.qwen，目录 700、文件 600）。当前 CHIPDESIGN_ENV_FILE 已设为 /home/aw/.config/chipdesign-agent/env.qianwen，**因此仓库根 .env 完全不会被 load_env_file 读取**：把 CHIPDESIGN_V2_CORS_ORIGINS 之类的非 LLM 变量写进 .env 不生效（实测重启后 /v2/health 的 cors_origins 仍为空，前端被浏览器拦）。需要 CORS 时必须把 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 作为进程环境变量传给 serve。load_env_file 兼容 UTF-8-SIG、按 splitlines 切行、已存在变量优先、不打印值；默认来源 env.qianwen 用 deepseek-v4.1-flash，env.qwen 用 qwen4-max，架构仍是单客户端，多来源靠文件切换与各自独立录制目录。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与
```

## [Q626] jsonl-line 2307  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="093565c5-6c57-466e-a648-7c26669dd2f1" title="chipdesign-agent 真实 LLM 录制回放链路打通与 .env 加载修复">
## Task description
- Core requirement: 用户填好 API 凭据后，验证 chipdesign-agent 的真实模型 record → replay 全链路是否可用。
- Task background: 项目通过环境变量（LLM_MODE / LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_RECORD_DIR）配置 LLM；此前因无凭据与出网受限，BLOCKER-003 处于 OPEN，仅用桩端点验证过机制；README 声称复制 `.env` 即可生效，但代码实际不读 `.env`。

## Execution process
1. 凭据定位：逐层探测仓库 `.env`、`.env.example`、Windows User/Machine 环境变量、WSL env 与 shell rc，均无非空 `LLM_API_KEY`；字节级脚本确认磁盘内容未变，判定为 IDE 缓冲区未落盘，改用终端交互式写入后成功落盘。
2. 出网探测：`api.openai.com:443` 不可达，dashscope / deepseek / bigmodel / moonshot 可达，据此选择国内兼容端点。
3. `app/runtime/env.py`：新增 `load_env_file()`（UTF-8-SIG 兼容 BOM、不覆盖已有环境变量、只返回键名不回显值）与 `env_file_path()`（由 `CHIPDESIGN_ENV_FILE` 指定路径或置空禁用）。
4. `scripts/run_workflow.py`、`scripts/smoke_llm.py`：启动时自动加载仓库根 `.env`，stderr 仅打印被读取的键名。
5. `app/agent/llm_transport.py`：空正文且 `finish_reason=length` 时错误信息给出 token 预算提示与 `reasoning_tokens`；新增 `max_tokens` 属性。
6. `app/agent/llm_factory.py`：新增 `LLM_MAX_TOKENS` 解析（默认 4096，非法值抛 `ConfigurationError`）并传入 HTTP 客户端。
7. `tests/conftest.py`：autouse fixture 设 `CHIPDESIGN_ENV_FILE=""`，避免本机真实 `.env` 污染用例（曾导致 `test_smoke_cli_reports_not_configured_without_key` 失败）。
8. 真实实测：record 退出码 0（RTL lint errors=0、仿真 tests=7 failures=0）；replay 同 digest、标注"非实时推理"、生成 RTL 与 record 逐字节一致；改需求后 replay 报 `LLM_UNAVAILABLE` 且不降级。
9. 文档回填：PROGRESS.md、BLOCKERS.md（BLOCKER-003 → CLOSED）、README.md、docs/security.md、.env.example。

## Related files
- /app/runtime/env.py
- /app/agent/llm_transport.py
- /app/agent/llm_factory.py
- /scripts/run_workflow.py
- /scripts/smoke_llm.py
- /tests/conftest.py
- /tests/unit/test_env_file.py
- /tests/unit/test_llm_factory.py
- /tests/unit/test_llm_transport.py
- /.env.example

## Notes
- 用户三次声称"已填好"但文件字节数始终为 775，根因是编辑器缓冲区未落盘而非权限或编码问题；应先做只读的字节级校验再怀疑格式，并用交互式终端写入绕开缓存。
- 首次真实录制失败并非鉴权问题：推理型模型把输出预算全部花在 `reasoning_content`，导致正文为空 + `finish_reason=length`，需调大 `LLM_MAX_TOKENS`。
- Windows PowerShell 经 `wsl -e bash -c '...'` 传参时圆括号会被吞掉造成语法错误，复杂命令改为先写 `.sh` 脚本再执行；非登录 shell 缺 `make`，需显式补 EDA PATH。

## Task overview
已完成：真实端点（maas.qianwenaiapi.com / deepseek-v4.1-flash）下 record → replay 全链路跑通并通过 digest 与产物一致性校验；补齐 `.env` 自动加载与 `LLM_MAX_TOKENS` 可配置；新增 70 项测试（57 单元 + 13 集成），`pytest tests/unit` 297 passed、全量 325 passed、`make verify` 通过；BLOCKER-003 关闭。遗留限制：真实录制文件含端点信息不入库，跨机 CI 需自行录制；Docker 沙箱（Phase 6）仍无实现代码。

## Notes
- 本记录末句"Docker 沙箱（Phase 6）仍无实现代码"已作废：Phase 6 交付 app/runtime/isolation.py 与 app/api/*，Phase 6.5 用真实容器（镜像 cda-eda:6.5）完成功能验证与 7 类逃逸负例，BLOCKER-002 已 CLOSED。
- 文中测试计数（297/325）为该时点快照；后续 Phase 5/5.5/6/6.5 之后全量为 488 passed，勿按旧数字判断当前规模。

## Notes
- 第 4 步"启动时自动加载仓库根 .env"已不再成立：2026-11-17 起仓库根不再有 .env，凭据先迁至 WSL ~/.config/chipdesign-agent/，同日又按用户要求迁回仓库 config/（config/env.qianwen 为默认、config/env.qwen 为第二来源，config/env.* 已 gitignore），由 ~/.profile 与 ~/.bashrc 条件式 export CHIPDESIGN_ENV_FILE 注入；生产侧交付 scripts/provision_config.sh 外置部署，见 docs/deployment.md。机制本身不变，只是默认路径改了。
- 同一链路已在第二个来源复验通过：qwen4-max 走公共端点 https://dashscope.aliyuncs.com/compatible-mode/v1，record 1.33s / replay 0.01s，录制目录 out/records-qwen 独立；其 workspace 专属端点（带花括号的写法 DNS 直接失败，去掉花括号后 HTTP 400 "Workspace endpoint is invalid."）不可用。
- 该记录未覆盖的事实：/mnt/c 是 drvfs，config/ 下 chmod 600 不生效（实测 -rwxrwxrwx），凭据保护实际依赖 Windows 账户 ACL；一旦启用 docker 隔离必须先外置。

## Notes
- 上一条"凭据迁回仓库 config/"已再次作废（2026-11-18 Phase E1 第二段实测）：仓库内既无 `.env` 也无 `config/env.*`（`ls -l .env` → No such file or directory），两份来源配置回到 WSL
```

## [Q627] jsonl-line 2316  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 waves 在 cocotb_runner.py 追加 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd`。
7. C-6 断言两次修正：初版按 `$2==p || index($2,p"/")` 过滤漏掉子挂载；WSL 下父目录存在但仅含通往挂载点的名字，故改为断言 PARENT_LIST/HOST_HOME_LIST 只允许那一个中间目录名。
8. F 收尾：`pytest tests -q` 488 passed（exit 0）；第一次 `make verify` exit 0；文档/换行修正后复跑 make verify 变红（3 failed, 485 passed），根因是 Docker Desktop 引擎后端 com.docker.backend.exe 退出、`docker info` 退出码 1，非隔离失效；据此给 `_run` 增加 `_fail_if_daemon_lost`（exit 125 或 daemon 报错时显式 pytest.fail 而非空 stdout 断言失败），并新建 BLOCKER-005。

## Related files
- /app/runtime/isolation.py — with_mounts/sandbox_mount_plan/ensure_writable_mounts/容器内 timeout 看门狗
- /app/runtime/process.py — ArgvWrapper 三参签名并传入 timeout_s
- /app/api/workers.py — 沙箱挂载布局接线
- /app/api/app.py — /health 复用真实 mount plan
- /app/tools/eda/cocotb_runner.py — 沙箱内 waves 改写 trace-file
- /tests/integration/test_docker_isolation.py — 10 项逃逸负例
- /tests/integration/docker_checks/*.sh — 容器内探测脚本
- /out/Dockerfile.p65 — 镜像 ENTRYPOINT/CMD 重置
- /docs/security.md — §8.5 真实容器证据与残留风险
- /PROGRESS.md — Phase 6.5 章节

## Notes
- 不能假定 daemon 在整个 CI 周期在线：重复跑资源类压测（fork 到 pids-limit、容器内分配超 memory、超时杀主进程）后引擎可能整体退出，使后续 docker 用例以 connect EOF 变红；汇报必须区分"隔离失效"与"基础设施掉线"。
- 判定"本次是否真跑了 docker 测试"需要三条独立证据：`-m docker` 选中并通过数、全量日志 grep skipped = 0、运行期间证据文件被追加容器内原始输出。
- 所有 A–F 结论只写入 out/p65_docker_evidence.log（append-only），未把失败的中间轮次删改成"通过"。
- 本条正文是 Phase 6.5 历史快照，其中环境值已过期：步骤 1 记录的 Server 28.3.2 / Docker Desktop 4.44.3 已被实测取代，当前为 Server 29.9.3 / Client 29.9.3 / Desktop 4.99.0（containerd b7a25261e029…、runc v1.5.2-0-g29dd3dc2）。步骤 2 产出的 cda-eda:6.5（sha256:97ab27db…）也已不是当前生效镜像；现行为 cda-eda:6.8 且因镜像被 prune 后重建，IMAGE_ID 为 sha256:ec23ab19df63…（≠ 原 6.8 的 sha256:9e2
```

## [Q630] jsonl-line 2359  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execution_service.py 50 passed（手写 in-memory store/adapter/providers 三替身，不用 Mock 库）、test_verification_workflow_models.py 16 passed、test_simulator_profiles.py 32 passed；全量单元 2500 passed；uv tool run ruff check app tests 全通过。
7. MySQL 集成：新建 tests/integration/test_eda_executions_mysql.py，覆盖 provider register→probe→approve→bindable 链与执行/回执/租约 SQL 语义，28 passed（一次性隔离 MySQL+MinIO）。
8. 真实执行证据：新建 tests/integration/test_p4_real_execution.py，用宿主 Verilator 5.050 + Cocotb 2.1.0 跑通导入的多文件 RTL bundle（3 文件、7 tests / 0 failures 来自真实 results.xml）、注入缺陷后真实失败、真实 lint 报告计数与 native 输出一致、覆盖率数字来自真实 coverage.dat，5 passed。
9. 发现并修真实资产缺陷：examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv 在 Verilator 5.050 下因 `count == DEPTH` 触发 %Warning-WIDTHEXPAND 被判致命而**根本编译不过**，导致 enhanced-v1 变异战役 4 条 suite 全部 INVALID/SIMULATION_RESULT_INVALID；先写 scratch/mutation_lint_probe.py 只读探测确认 golden 与 8 条登记变换的候选都受影响，再在该文件内加 verilator lint_off WIDTHEXPAND/lint_on 抑制（不改端口/时钟/复位与语义，不动登记变异计划与公共配方），复跑控制组得 4/4 SURVIVED 且真实计数 6/7/3/3。
10. 遗留：mutation_real 标记尚未注册进 pyproject/conftest/Makefile，36 次仿真的完整变异战役未收口；d8（formal/synthesis/netlist/commercial 的 BLOCKED 取证）与 d9（PROGRESS.md P4 章节 + 前端门禁）未开始；BLOCKERS.md 被 IDE 锁定无法写入 BLOCKER-015。

## Related files
- /app/persistence/workflow_schema.py
- /app/persistence/profiles_schema.py
- /app/persistence/table_layout.py
- /app/verification/execution_mo
```

## [Q632] jsonl-line 2371  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指向同一份底层分层集合，磁盘上并不存在多份拷贝；排查镜像"重复"时必须先看 IMAGE_ID 是否相同，只有 IMAGE_ID 不同才可能是真实额外占用。当前唯一在用镜像为 6.9（`backend/.env.local` 的 EDA_DOCKER_IMAGE），6.6/6.8 仅作历史留档。
</memory>
<memory id="82bf172e-b8db-41fc-aeb5-f31809a02890" title="受管容器执行不得依赖宿主超时与自动删除来收口">
Bug class: 企业 v3 受管容器执行（app/sandbox/controller.py + app/scheduling/queue.py）中"宿主超时即认为作业结束"与"用 --rm 换清理便利"两类静默失效。

Root cause: 一次性 `docker run` 模型下宿主 subprocess 超时只终止本地 CLI，容器由 daemon 托管继续运行并写入 bind 挂载目录；改成长生命周期容器后该假设仍在多处代码里残留。同时 `--rm` 会在容器退出的瞬间抹掉 inspect/stats/logs/OOM 证据，使失败归因（TIMEOUT / OOM / NOT_INSTALLED / LICENSE_UNAVAILABLE / ASSERTION_FAILURE）无法建立，而资源配额又必须在"确认旧容器及其子进程已停止"之后才能释放，否则迟到旧 Worker 会与新作业争同一份算力。

Fix pattern: 容器创建不带 `--rm`，终态一律走"先取原生日志 → inspect 状态与 OOMKilled → stats 峰值 → 写 events outbox 与 metrics 采样 → 再 stop/kill → 由 controller 确认后释放 resource lease"；fencing_token 作为所有终态写回的条件（UPDATE ... WHERE fencing_token=%s），不匹配直接拒；配额行可能不存在导致并发超卖，故 claim 事务内按 tenant 行 → job 行 → quota 行 → host 行的固定加锁顺序建立互斥点；白名单 CommandSpec 需扩展允许以 `-` 开头的动态位置参数，否则 `docker create --mount=...` 形态无法通过既有伪 flag 拦截。

Reusable lesson: Don't rely on the host-side timeout or `--rm` to guarantee a containerized job is finished and auditable, because the engine keeps the workload alive and destroys the evidence needed for failure classification; instead always pair an in-container watchdog derived from the host timeout with explicit collect-then-remove or
```

## [Q633] jsonl-line 2373  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指向同一份底层分层集合，磁盘上并不存在多份拷贝；排查镜像"重复"时必须先看 IMAGE_ID 是否相同，只有 IMAGE_ID 不同才可能是真实额外占用。当前唯一在用镜像为 6.9（`backend/.env.local` 的 EDA_DOCKER_IMAGE），6.6/6.8 仅作历史留档。
</memory>
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda容器内工具链路径与Python依赖实测">
chipdesign-agent 的 EDA 容器**内部**运行环境实测事实（2026-11-20，镜像来源与演进链以《Docker 沙箱隔离实现清单与 cda-eda 镜像演进链》为准）：

- 当前生效镜像 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…）。
- 容器内工具链全部位于 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`——镜像内 `/opt` 只有 `eda` 一个子目录。
- 容器内 Python 必须自带 pydantic 才能导入 app 侧模块；6.9 已装齐与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 的表现是容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，而仿真结果被记为 ERROR / SIMULATION_RESULT_INVALID，不会直接暴露成依赖错误。
- 镜像只存在于宿主侧 Docker 引擎：容器内部既无 docker CLI 也无 daemon，无法从容器内再套一层容器或查询镜像列表。
- 宿主侧仍是双解释器：pytest/工具层用 `~/.venvs/cda/bin/python`，仿真所需 cocotb 在 `~/.local/eda`（micromamba）环境；宿主 PATH 有 g++，故同一份 CXX 回退配方两侧通用。
- 触发形态：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 <venv python> scripts/run_ladder.py --design <d> --seed 20261112 --repeats 3`；不加 `--trusted` 即走 fail-closed，引擎或镜像不可用时返回 ISOLATION_UNAVAILABLE 而不降级为宿主执行。
- commit 派生新镜像时必须用 `--change` 复位 User=1000:1000、Cmd=["/bin/bash"]、WorkDir=/work 三项配置基线，否则继承临时容器的 root 用户与 pip 命令。
</memory>
<me
```

## [Q635] jsonl-line 2386  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不
```

## [Q636] jsonl-line 2400  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q638] jsonl-line 2420  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探测是两段式而非一次完成：`EdaProviderService.start_connection_test()` 返回的是**派发瞬间**的 RUNNING 占位记录（其 `findings` 为 None），即使默认 dispatcher 是同步 inline 执行、数据库里那一行已终结，返回值也不会刷新。要拿终态必须再调 `run_connection_test(scope, probe_id)`（对已终结探测是幂等重放，source 标记为 replay）。因此任何"注册→探测→批准"链路都要写成两步，且 `approve` 只接受已终结探测的 result_checksum。

2. 治理对象的层级是硬约束：`EndpointApproval` 的作用域只允许团队级或项目级，传 workspace 级 ResourceScope 会在 **模型构造期** 直接 ValidationError（不是运行期授权失败）。而 `platform_registry_entries` 主键是 (tenant_id, entry_id) 不含 scope_key——同一租户下重复用固定 entry_id 建条目会撞主键，所以按作用域反复建夹具时必须给 entry_id/provider_id 加唯一后缀；`provider_version_id` 由 uuid4().hex 生成，正好满足下游 StableId 的 ^[0-9a-f]{32}$ 约束，测试里自造 "pv-xxx" 形式会让远程回执构造失败。

3. 本地与远程执行证据分属两张账：远程回执表 platform_execution_receipts 在存储层直接拒绝携带 container_execution_id 的回执（本地容器身份属于 platform_unified_tool_executions 台账，一个 attempt 的全部工具调用共享同一 container_execution_id/image_id/trace_sha256，只有 command_key 逐次不同）；`execution_store.container_ledger()` 即从该台账投影 LocalContainerReceipt，台账为空就明确失败，绝不用假 container ID 通过旧的发布门禁。同时 `ExecutionReceiptRow` 的 remote_job_id 允许为空（submit/recover 前置动作尚无作业身份），非 submit/recover 动作在无作业身份时被拒。

适用于 app/verification/{provider,execution}_{models,store,service}.py 及其 API/测试接线；不适用于 legacy v2 一次性 docker run 路径。
</memory>
<memory id="439a9889-33a5-4953-9f50-171e767ba00b" title="幂等写路由用实时状态校验If-Match会使重试回执不可达">
Bug class: 幂等写端点在 HTTP 层被"实时状态 If-Match 校验"挡住，导致成功后的原样重试永远读不到回执

Root cause: `app/api/v3/ide_designs.py` 的 apply_import 初版在进领域服务前调用 `current()`，用数据库**当前**草稿版本校验客户端 If-Match；而操作成功后草稿版本必然推进，客户端带着旧 ETag 重试时先撞 412，服务层里"先查幂等回执再 CAS"的逻辑（asset_import.py 中 bind → replay read → CAS 前检）根本执行不到。同类正确模式已在 restore 路由存在：If-Match 绑定的是**请求体自身声明**的期望值（restore_etag 由 payload 构造），真实 DB CAS 放在领域服务内部。

Fix pattern: 写端点若带幂等键，请求 DTO 必须显式携带期望前置条件字段（如 ImportApplyRequest.source: DraftPrecondition），路由级 require_if_match 只校验"If-Match == 由请求声明值算出的 ETag"，把与实时状态的比对全部下沉到领域服务的"先回放后 CAS"顺序里。

Reusable lesson: Don't 在带幂等键的写路由上用"读取实时状态再校验 If-Match"的 helper 做前置检查，because 成功重试必 412、回执在 HTTP 层不可达且单测在服务层直接调用发现不了；instead 让期望值随请求体走、实时 CAS 留在服务内。适用于本仓库任何新增 IDE 写端点（commit/restore/apply/import-apply）；不适用于纯读端点的缓存 ETag。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="前端经 artifacts 端点取产物字节并显式绑定版本">
前端 web/src/api/client.ts 统一通过 /
```

## [Q639] jsonl-line 2423  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q647] jsonl-line 2490  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="54fc5988-e280-45f2-9407-ed65a2ee957a" title="同源边缘入口端口与本机存储迁移现状缺口">
chipdesign-agent 同源边缘入口（`scripts/serve_web.py --dist web/dist`）的实时接线状态与已知环境缺口（本轮启动与浏览器实测得出）：

- 三件套端口：v2 API 127.0.0.1:8000、v3 企业 API 127.0.0.1:8001、同源前端边缘 127.0.0.1:8080；边缘用 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` 决定反代目标，未配置的一侧返回 JSON 503 而不是 SPA。
- 存储容器不在 compose 的 restart 策略保护内：Docker Desktop 重启后 `cda-storage-mysql` 会以 Exited(128) 遗留，必须显式 `docker start cda-storage-mysql`（minio 通常自动恢复），否则 v3 在 ensure_schema 阶段 fail-closed。
- 本机 MySQL 迁移现状不对称：`cda_test` 有 66 张 `platform_*` 表并含 phase13 设计表，`cda_main` 只有 36 张且缺 `platform_designs` 等设计表，`cda_scratch` 为空库。因此 `.env` 里的 `CDA_MYSQL_PROFILE=main` 会让 v3 启动直接失败，实时验证需临时改用 test profile。
- 前端外壳对 v2 健康的依赖（本轮已修）：`web/src/components/TokenGate.tsx` 原先只要 `/v2/health` 失败就用 "Cannot reach the API" 替换整个 SPA，导致不含 v2 上游的实例连 `/login` 与 `/workspaces/*` 都进不去；现改为 v2 与 v3 双双不可达才拦截，v3 可达时放行由各自页面自报错。
- 一次性隔离实例可另占端口（如 8100 前端 + 8101 v3），登录方式用 local_token 模式下的开发者账号或 bootstrap 令牌；bootstrap 令牌是一次性的，第二次使用即 401，属预期 fail-closed，不应据此判定鉴权故障。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="f8719062-7260-4073-a27b-080dde73effd" title="本机 MySQL/MinIO 数据走宿主 bind mount 而非 Docker 卷">
chipdesign-agent 开发机的持久化存储实际落点（`docker inspect cda-storage-mysql cda-storage-minio -f '{{json .HostConfig.Binds}}'` 实测）：

- 真实库数据不在 Docker 卷里，而是 Ubuntu 侧的宿主目录 bind mount：`/home/aw/.local/share/chipdesign-agent/storage/mysql:/var/lib/mysql`、`.../storage/minio:/bitnami/minio/data`；MySQL 还只读挂了仓库内 `docker/mysql/init/01-schemas.sql` 与 `10-apply-passwords.sh` 两个初始化脚本。实测该目录占用 mysql 238M / minio 158M。
- 因此同名具量卷 `cda-storage-mysql-data`（217.5 MB）、`cda-storage-minio-data`（9.75 MB）是改用 bind mount 之前的遗留副本，自建立起不再被任何容器引用，删除它们不影响当前运行数据——但判断前必须逐容器核对 Mounts，不能凭卷名推断归属。
- 这两个 storage 容器的 restart policy 是 unless-stopped，但 Docker Desktop/WSL 重启后仍可能以 Exited 遗留（本轮实测 `Exited (127)`），需显式 `docker start cda-storage-mysql` 并用 health 轮询确认 healthy 后才能跑 storage_docker 标记的集成用例。
- Ubuntu 发行版盘经 `wsl --manage Ubuntu --set-sparse true` 转为稀疏后，其 `/` 挂载本身带 discard，后续删除会逐步自动回收宿主空间；未转稀疏前 `fstrim` 不会改变宿主分配量。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q649] jsonl-line 2499  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不
```

## [Q651] jsonl-line 2509  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="92d3f4a8-9be6-47a3-a0a2-fd58fb2a01f6" title="图生RTL候选与v3主入口收口及隔离统一实例验收">
## Task description
- Core requirement: 用户指出前端仍是"canvas 手动绘画→导出 JSON→另开 New run→Verify 指向历史 run"，要求按既定规划重做设计前端流程布局，并选择最大范围方案：换主入口 + 打通画布到 run + 新增图生 RTL。
- Task background: 仓库存在两套并行前端——v2 旧控制台（/canvas BlocksPage、/runs/new、/runs）与 v3 WorkspaceFlow（/workspaces/:t/:p/:w/designs→canvas→run→results）。后端 app/api/v3/designs.py 明确注释不做图→RTL 推导，draft.diagram 只原样存取；app/agent/v2/designer.py 已有 LLM 结构化生成 RTL 通路可复用。

## Execution process
1. 新建 app/design/diagram_rtl.py：定义 DiagramGenerateRequest/View Pydantic 模型；实现确定性 lint（io 块端口方向/位宽、块与端口重名、nets 引用缺失）；顶层端口 = io 块 io_direction，符号宽度（如 DATA_WIDTH-1:0）记 warning 不猜值；生成后逐项对齐 module 名与端口集合，不符重试一次（MAX_ATTEMPTS=2），仍不符 fail-closed 抛 DesignGenerationError；规格优先取 app/verification/registry 登记副本，未登记只用需求文本并在 spec_source 标注；无 LLM 抛 LLMUnavailableError。
2. app/api/v3/designs.py：注册 POST {WORKSPACE_DESIGNS}/{design_id}/generate，走 require_csrf + Action.EDIT_DESIGN 授权链，端点只返回候选、绝不写 draft。
3. web/src/api/workspace.ts：WorkspaceClient 增加 generate() 方法与 DiagramGeneration/DiagramGenerationRequest 类型。
4. 新建 web/src/components/GenerateRtlPanel.tsx：用 lib/blockdiagram/doc.ts 的 scopeToLegacy 把 CanvasDoc 拍平成 blocks/nets（过滤无端口块并提示跳过数），需求≥8字符才可提交，展示 checks/warnings/provenance/disclaimer，Apply to draft files 同路径覆盖、entry_file 指向生成的 source。
5. web/src/pages/WorkspaceFlow.tsx：DraftEditor 内接入 GenerateRtlPanel；空间首页 index 由 Overview 改为 Navigate to designs；修正 DraftDiagram 过期文案。
6. web/src/components/SidebarNav.tsx 重写：WORKSPACE(v3) 组含 Designs/Canvas(最近设计)/Runs/Results，LEGACY CONSOLE(V2) 组保留 Overview/Canvas/New run/Runs/Designs/Artifacts，ENTERPRISE 组含 All workspaces/Console；新建 web/src/lib/workspaceLink.ts 负责路由解析空间、localStorage 记忆最近空间与设计、跨空间记录忽略。
7. web/src/components/TokenGate.tsx 修复真实缺陷：原先仅 /v2/health 失败即锁死整个 SPA，改为 !health.data && !enterpriseAvailable 才拦截，v3 可用时放行 children，使无 v2 上游的隔离实例可用。
8. 顺带修 20 个既有红测试：app/workflow/v2/registry.py 整体替换为转发 app/verification/registry 的兼容 shim（消除第二份注册表导致的"注册表已变化"16 例）；test_debug_prompt_inputs.py 补三条 v2 模块的 HIDDEN_PATH_ALLOWLIST 白名单；scripts/serve_web.py _forward 补 Host/X-Forwarded-Host/X-Forwarded-Proto 覆写与 Forwarded 丢弃；test_v2_retirement_phase2.py 与 test_serve_web.py 的 410 断言改写为 v2 恢复后的反代语义。
9. 环境实测发现边界：CDA_MYSQL_PROFILE 同时决定平台库/索引表/桶；require_unified_scratch_configuration(restore=True) 要求平台库本身名为 cda_unified_scratch_<12hex> 且同名桶，故无法在实时 cda_test 上开统一链。cda_main 缺 phase13 设计表（36 vs cda_test 66 张 platform_*）。
10. 新建 scratch/tools/serve_unified_isolated.py 起一次性隔离实例（独立 MySQL+MinIO 容器、动态端口、退出精确删自有容器、prune 局部缓存），配 scratch/tools/e2e_unified_instance.py 走 login→create design→PUT draft→commit revision→submit managed-simulation→poll→manifest→results.xml。
11. 验证结果：后端 tests/unit 1891 passed、ruff check app tests 全通过；前端 75 文件 668 项通过、typecheck/build 通过；隔离实例 E2E run 7b23f80f46c74ac3b941a971785f8347 状态 PASSED、原生 results.xml 判定 7/0/0，证据落 scratch/unified-live-953fcd676029/。

## Related files
- /app/design/diagram_rtl.py
- /app/api/v3/designs.py
- /web/src/components/GenerateRtlPanel.tsx
- /web/src/lib/workspaceLink.ts
- /web/src/components/SidebarNav.tsx
- /web/src/components/TokenGate.tsx
- /web/src/pages/WorkspaceFlow.tsx
- /app/workflow/v2/registry.py
- /scripts/serve_web.py
- /scratch/tools/serve_unified_isolated.py

## Notes
- PowerShell 下 curl 是 Invoke-WebRequest 别名不支持 -s、`$?`/`||`/`2>/dev/null` 会被先展开或报错，复杂命令必须落成 .sh 文件经 wsl bash 执行。
- 一次性 bootstrap 令牌用一次即失效（fail-closed 正确行为），改用 OpenAPI 路由表核对端点装配，不
```

## [Q660] jsonl-line 2622  (命中: 不动, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="eff98819-d874-40d3-9073-07d9ed609cb8" title="双画布 P3/P4 执行层落地：迁移、typed receipts 与真实执行取证">
## Task description
- Core requirement: 用户指令"P2 不需要收集证据了，我检查过正常的，你直接到 P3 再继续。中间不需要我抉择，你自己全自动运行几个小时"，即无人值守连续推进双画布 IDE 的计划阶段（P3 工作流画布后端契约 → P4 分布式执行安全与 Remote EDA Provider + 真实执行证据）。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与 unified_01..13c 迁移；RTL Structure Canvas 侧（P0–P2）已收口，Verification Workflow Canvas 的独立图模型、Task 绑定、Simulator Profile 持久化、Remote Provider 生命周期与 typed receipts 均为零实现。计划文件明确禁止编辑，缺口只能靠实施承接并写进 PROGRESS/决策记录。

## Execution process
1. app/persistence/workflow_schema.py 新增 unified_14_task_workflow（platform_verification_workflows / _draft_versions / _versions / _plan_bindings / _task_bindings），app/persistence/profiles_schema.py 新增 unified_15_profiles_providers（platform_simulator_profiles / _profile_versions / platform_eda_provider_versions / _probes），两者以 *ASSET_MIGRATIONS 之后的追加方式接入 UNIFIED_MIGRATIONS，保持前 11 个受保护迁移 checksum 不变。
2. 修 table_layout.py 的真实缺陷：verify() 查 information_schema.KEY_COLUMN_USAGE JOIN REFERENTIAL_CONSTRAINTS 时未过滤非外键约束行，导致"唯一索引与外键同名"这一合法写法让 sorted() 崩在 str < None；补 `AND k.REFERENCED_TABLE_NAME IS NOT NULL`，并把 profile 版本表的外键改为显式声明同名索引。
3. 修 tests/integration/test_asset_migrations_mysql.py 的尾部假设：改用 CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS, *EXECUTION_MIGRATIONS) 派生基线，避免新迁移被误判为资产域步骤。
4. 新增领域四层：workflow_models.py（verification-workflow@1 节点目录/校验/编译 DAG）、workflow_store.py + workflow_service.py（草稿 CAS 与已发布版本分离、结构错误与环境不可用分开）、profile_models/store/service.py（复用 app/scheduling/models.py 的 decide_resources 做资源 clamp、实验性 simulator 必须绑 Provider）、execution_models.py（LocalContainerReceipt / RemoteProviderReceipt 判别联合 + SubmitIdentity + 状态机）、execution_store.py + execution_service.py（attempt 唯一、fence 条件写回、回执 seq 冲突拒绝、mark_lost 封闭路径、container_ledger 投影本地回执）。
5. 关键设计裁决：schema 判别沿用整数 alias="schema"（与既有草稿一致）而非字符串；simulator_profile_id 只建索引不建外键（指向表在 unified_15 创建）；远程回执 remote_job_id 允许为空（submit/recover 前置动作无作业身份）；证据必须同时点名工具与摘要，否则拒收。
6. 单测与门禁：tests/unit/test_execution_models.py 50 passed、test_execution_service.py 50 passed（手写 in-memory store/adapter/providers 三替身，不用 Mock 库）、test_verification_workflow_models.py 16 passed、test_simulator_profiles.py 32 passed；全量单元 2500 passed；uv tool run ruff check app tests 全通过。
7. MySQL 集成：新建 tests/integration/test_eda_executions_mysql.py，覆盖 provider register→probe→approve→bindable 链与执行/回执/租约 SQL 语义，28 passed（一次性隔离 MySQL+MinIO）。
8. 真实执行证据：新建 tests/integration/test_p4_real_execution.py，用宿主 Verilator 5.050 + Cocotb 2.1.0 跑通导入的多文件 RTL bundle（3 文件、7 tests / 0 failures 来自真实 results.xml）、注入缺陷后真实失败、真实 lint 报告计数与 native 输出一致、覆盖率数字来自真实 coverage.dat，5 passed。
9. 发现并修真实资产缺陷：examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv 在 Verilator 5.050 下因 `count == DEPTH` 触发 %Warning-WIDTHEXPAND 被判致命而**根本编译不过**，导致 enhanced-v1 变异战役 4 条 suite 全部 INVALID/SIMULATION_RESULT_INVALID；先写 scratch/mutation_lint_probe.py 只读探测确认 golden 与 8 条登记变换的候选都受影响，再在该文件内加 verilator lint_off WIDTHEXPAND/lint_on 抑制（不改端口/时钟/复位与语义，不动登记变异计划与公共配方）
```

## [Q661] jsonl-line 2626  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="250b8422-c8d9-471a-bea9-9b94d64d00f4" title="工作区 scratch 与 Docker 容器清理的计划与分批执行">
## Task description
- Core requirement: 规划并执行 chipdesign-agent 工作区 `scratch/` 无用文件与 Docker 侧不需要容器的清理，产出可执行计划并在逐次批准下落地。
- Task background: 分支 feat/platform-overhaul 的 P0–P4 已收口，C 盘占用 92%；仓库既有 `docs/scratch-retention.md` 规定运行目录实际清理必须逐项 `--run-id` 并获用户批准，禁止通配符与全量 apply；`scripts/reclaim_containers.py` 是容器/卷回收入口但对本机遗留容器命名不识别。

## Execution process
1. 只读取证先行：`app/runtime/workspace.py` 的 `clean_scratch --dry-run` 给出 1,660 个到期候选（simulation 1291 / batch 212 / formal 61 / coverage 60 / regression 36）；Windows 原生盘点得 `run-*` 3,195 个 / 46,317 文件 / 1,043.32 MiB，mtime 超 7 天 1,678 个中 1,660 个带 finished.json，两套口径吻合。该 dry-run 在 drvfs 上耗时约 22 分钟，首轮被 timeout 打掉且输出为 0 字节（结果只在末尾一次性 print）。
2. 保留集定界：核对 `runs/regression.db`、`runs/archive/**.sql`、`out/`、`artifacts/` 后确定 40 个候选仍被台账指名（36 个 regression 批次 + 4 个 simulation），磁盘代价仅 4.78 MiB，固化为 `scratch/plan_keepset.ids`；grep 扫 108 文件与 Python 扫 25,194 文件两套独立口径都得 40。同时证实 `regression.db` 的 672 个 ArtifactRef 全部解析不到磁盘（整仓 find 'regress-*' 零命中），属既有缺陷而非本次删除造成。
3. Step 2 存储冷备份：`scratch/tools/backup_storage_cold.sh` 停机打包 mysql/minio datadir，产出 17 MiB 归档并 sha256sum --check 通过；验证成员非空（mysql 303 个含 .ibd 与 16 MB undo_001、minio 39,354 个）后才继续。
4. vhdx 归属证伪：注册表 `Lxss\*\BasePath` 显示 docker-desktop 的发行版盘只有 96 MiB，22,901 MiB 的 `Docker\wsl\disk\docker_data.vhdx` 不属于任何发行版，`wsl --manage` 管不到；`fsutil sparse queryflag` 证明两盘原本均非稀疏；guest 内 `/dev/sdd` 挂载选项无 discard。
5. Ubuntu 盘稀疏化：`wsl --manage Ubuntu --set-sparse true` 成功打开稀疏标志，但文件体积未变；补 `--compact` 报 `ERROR_VIRTUAL_DISK_LIMITATION`（稀疏盘不允许一次性压缩，二者互斥）；改用 `GetCompressedFileSizeW` 测真实分配量，`fstrim` 仅回收约 12 MiB。净收益 +0.35 GiB。
6. Step 1 删除（逐项批准后）：`docker rm -v` 四个 `cda-uni-{mysql,minio}-*` 孤儿容器 + `docker volume rm` 两个 LINKS=0 匿名卷；删前用 `{{json .Mounts}}` 取证确认四者全是 `/var/lib/docker/volumes/<hex>/_data` 匿名卷、零 bind mount，故不会碰到真实库数据。结果 Containers 7→3、Local Volumes 16→8 / 2.285 GB→1.184 GB，Images 与 Build Cache 不变。
7. 拦下并定界一个真问题：预检发现 `cda-storage-mysql` 已 Exited(127)，`State.Error` 为 OCI bind-mount "not a directory"（源文件 `docker/mysql/init/01-schemas.sql` 完好且 git 未标删除），只用了非破坏性 `docker start` 即恢复 running/healthy，未重建容器或改 compose。
8. 文档回写：`PROGRESS.md` 新增 Step 2/Step 1 执行记录小节并修正状态表"历史产物清理"行（+45/−1 行）、`docs/scratch-retention.md`《变更记录》追加 2026-12-06 条（+2 行）、计划文档 §4/§9/§10 同步；引用路径逐个 Test-Path 核验存在。

## Related files
- /scratch/cleanup-plan-20261206.md — 清理计划与逐步执行记录
- /scratch/plan_keepset.ids — 40 个保留集 run_id 清单
- /scratch/plan_measure.py — 候选体积与引用交集测算
- /scratch/step2_compress.ps1 — 关 Docker、停机、Ubuntu 盘稀疏化
- /scratch/step2c_fstrim.ps1 — GetCompressedFileSizeW 真实分配量测量与 fstrim
- /scratch/step1_precheck.ps1 — 删除前容器/卷/挂载取证
- /scratch/step1_apply.ps1 — 按精确名字执行 docker rm -v 与 volume rm
- /PROGRESS.md — 瘦身审计新增执行记录小节
- /docs/scratch-retention.md — 变更记录追加磁盘回收不可行结论
- /scratch/tools/backup_storage_cold.sh — 既有冷备份脚本（复用未改）

## Notes
- 最大误判是把"vhdx 压缩能拿回十几 GiB"当成计划最大项：真实原因是 `docker_data.vhdx` 不是 WSL 发行版磁盘且非稀疏，三条命令行路径全部无效，最终只拿到 +0.35 GiB。应先证伪路径再量化收益。
- 删除 1.101 GB 卷后 guest 内 df used 降 1.0 GiB，但宿主 vhdx 分配量逐 MiB 未变 → Docker 侧删除不会把空间还给 C 盘，只有减少工作区实体文件才有效。
- `.Length` 对稀疏文件返回逻辑长度，会误判"没缩小"，必须用 `GetCompressedFileSizeW`（低 32 位是返回值，高 32 位走 out 参数）。
- PowerShell 转发踩坑三连：裸 `echo;` 让终端进入交互等待、`inspect -f` 模板里的换行转义使证据整段为空、单引号内管道符被剥离；一律改为落盘 .ps1/.sh 并用 `{{json ...}}` 输出。
- 有副作用的 wsl/docker 命令会被沙箱令牌拒绝（同形态只读命令成功即证明是权限而非故障），需申请跳出沙箱重跑同一条命令。
- 计划文档写入后必须回头核对内部一致性：曾出现小节序号插入错位、表格单元格嵌套反引号、把未实测的收益写成结论。

## Task overview
co
```

## [Q662] jsonl-line 2630  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q665] jsonl-line 2636  (命中: Canvas, 双 Canvas)
```text
<system-reminder>
The current system time is Tuesday, December 8, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# ChipDesign：激进交付策略调整——解除环境就绪前置依赖

从现在开始，调整项目执行策略。

本项目采用 Feature-First、Implementation-First 模式。优先实现完整产品功能，不再要求所有本机环境、商业许可证和外部服务在开发阶段全部就绪。

## 一、调整原有 BLOCKER 处理方式

原有 BLOCKER 不再自动构成开发停止条件。

请区分：

1. Implementation Blocker：阻碍代码和功能实现，必须优先解决。
2. Environment Blocker：阻碍真实工具运行，但不阻碍接口、配置、Adapter 和前端功能实现。
3. External Dependency：需要管理员提供凭证、许可证、远程服务或其他外部资源。

只有真正影响安全性、数据完整性或核心架构的阻塞，才允许停止对应开发任务。

不得因为环境不可用而放弃实现相应产品功能。

## 二、允许自主处理本地环境

在当前工作环境权限允许的范围内：

- 自主检查 Docker、WSL、宿主机和现有镜像。
- 自主拉取公开 Docker 镜像。
- 自主构建和扩展 EDA 执行镜像。
- 自主安装无需人工授权的软件依赖。
- 自主修复依赖锁文件，但必须使用真实解析结果和真实 wheel 哈希。
- 对需要 sudo、管理员权限或外部授权的操作，明确列出命令和影响，不得绕过权限控制。
- 不得伪造依赖、镜像、工具安装状态或测试结果。

网络不可用时，继续实现不依赖网络的功能。

## 三、BLOCKER-008 OIDC

不要再把 OIDC 整体作为后续开发的前置条件。

立即实现：

- OIDC Provider 配置模型。
- Issuer、Client ID、Client Secret、JWKS URI、Redirect URI。
- Authorization Code Flow。
- State、Nonce、PKCE 校验。
- JWT 签名、Issuer、Audience、有效期校验。
- 用户身份映射和权限绑定。
- Token 刷新、失效和异常处理。
- 管理员配置界面。
- 配置测试与连接状态。

缺少真实依赖时，可以先实现代码和测试结构，但不能用跳过签名校验的方式假装认证成功。

## 四、Phase 9：开源 EDA

优先完成：

- Yosys Provider。
- SymbiYosys Provider。
- Z3 Provider。
- 工具版本和执行参数配置。
- 本地工具路径和 Docker Image 两种执行模式。
- 执行状态、日志、Artifact 和 Report 映射。
- Environment Unavailable 错误处理。

允许自主拉取公开镜像和安装工具。

如果实际工具无法安装，仍然完成 Adapter、配置、任务生命周期和前端入口，不得将未真实运行的任务标记为成功。

## 五、Phase 12：商业 EDA

商业 EDA 在本阶段只要求实现产品能力和集成架构，不要求购买许可证或实际运行商业仿真。

实现以下 Provider / Adapter：

- Synopsys VCS。
- Cadence Xcelium。
- Siemens Questa。
- OpenROAD。

其中 OpenROAD 与商业仿真器的许可模式不同，应分别处理。

实现：

1. 统一 EDA Provider 接口。
2. 各工具独立 Adapter。
3. 远程执行节点接口。
4. 工具版本和能力声明。
5. License Server 配置。
6. 执行请求、状态、日志、Artifact 和结果映射。
7. 超时、取消、失败和重试处理。
8. 管理员配置界面。
9. Provider 健康检查。

真实商业许可证、远程执行节点或工具缺失时，显示 Not Configured / Environment Unavailable，不要求真实商业 EDA 验收。

禁止伪造仿真结果。

## 六、统一管理员配置中心

实现 Admin → Integrations / Execution Providers。

统一管理：

- LLM Providers。
- OIDC Identity Providers。
- Open-source EDA Providers。
- Commercial EDA Providers。
- Docker Images。
- Remote Execution Nodes。

管理员可以通过前端配置服务地址、模型、工具路径、镜像版本、并发、超时和必要凭证。

安全要求：

- Secret 后端加密存储。
- 前端只显示脱敏值。
- 不允许通过普通 API 读取完整 Secret。
- 日志和异常信息不得泄露凭证。
- 配置修改有权限校验和审计记录。
- 不允许将管理员凭证硬编码进代码或镜像。

## 七、DashScope

实现通用 LLM Provider 配置：

- API Endpoint。
- API Key。
- Model Name。
- Timeout。
- Concurrency。
- Retry Policy。
- Token Usage。

不再要求本轮四样本全部 Live 通过。真实端点不可用时，明确报告环境错误。

## 八、前端优先推进

不再等待以上环境全部就绪。

立即继续双 Canvas 产品开发，打通：

RTL Structure Canvas
→ Revision
→ Verification Task
→ Workflow Canvas
→ Run
→ Agent Debug
→ RTL Patch
→ Re-Verification
→ Report。

所有 Provider 必须接入真实配置和执行状态。

## 九、执行纪律

不要再输出一份长篇计划后停止工作。

直接从当前工作区开始：

1. 固化已经验收的正式代码。
2. 盘点现有 Provider、Adapter 和配置接口，避免重复实现。
3. 优先完成双 Canvas 的端到端功能。
4. 并行实现统一管理员配置中心。
5. 逐步接入各类 Provider。
6. 每完成一个功能，执行必要测试并继续下一个任务。

除非遇到不可逆数据操作、安全风险或必须人工授权的操作，否则不要暂停等待确认。

最终目标是尽快交付一个功能完整、可以通过管理员配置接入外部服务和 EDA 工具的 RTL Agent 产品。

**开发阶段不要求所有外部环境已经就绪；要求产品功能、接口、安全机制和错误状态处理已经实现。**
</user_query>
```

## [Q666] jsonl-line 2637  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="4e1fa5c8-76a6-42ff-a6c0-3d539c44c370" title="ChipDesign Agent 项目概述与核心能力">
项目定位：ChipDesign Agent 是芯片 RTL 设计与验证工作台，从自然语言需求和结构化规格出发，管理设计草稿与不可变 Revision，组织 Verification Task/Plan，通过统一 DAG 调度真实 EDA 作业，把原生仿真结果作为可核验证据归档。

当前产品入口：v3 API + Workspace Canvas + 独立 Worker（旧 v2 Runner 已退役）

核心能力模块：
- 设计管理：Draft、CAS 冲突检测、不可变 Revision、历史 Diff
- 验证编排：Design → Verification Task → Plan → Run
- Workspace Canvas：Canvas 2D 设计编辑、Task/Plan 编排
- 统一执行：固定 Workflow/Revision 的 DAG、Job/Attempt/fencing
- 隔离与资源：Docker 受管容器、只读输入、CPU/内存/PID 限制
- 证据与回归：原生 XML 判定、权威 Run Manifest、基线 Regression
- 存储：MySQL 元数据 + MinIO 产物字节 + 本地缓存
- 鉴权：OIDC / local_token / none

安全红线：不伪造仿真结果、工具缺失返回 NOT_INSTALLED、不使用 shell=True、不硬编码密钥

明确边界：非生产签核工具，开源后端链路为演示级（signoff: false）
</memory>
<memory id="e9d2a201-f563-4292-8e25-9e090c63a560" title="沙箱观测、多租户隔离、配额与 Docker 运维目标定义">
chipdesign-agent 规划中的平台治理四板块，边界由用户显式定义：

一、沙箱观测性与自定义运行配置
- 安全红线：控制台禁止提供容器终端、SSH 或沙箱内部网络直连入口，避免破坏隔离性与任务可复现性；只读基准资产（spec.yaml、Golden RTL、参考模型、形式化配置）在沙箱内只读挂载，Agent 修改与运行输出严格限定在独立工作区。
- 观测指标：实时展示当前与峰值 CPU、内存用量与上限、已运行时长与超时阈值、当前阶段与状态（排队中/运行中/通过/失败/超时/OOM）、退出码、关键日志摘要、文件 Diff 与归档产物引用。
- 异常归因必须区分四类：逻辑或断言失败（非零退出码）、超时强杀、内存超限 OOM、工具或环境异常，以便前端播报与 Agent 采取不同重试策略。
- 运行配置：New run 与局部重跑配置区提供预设档位（轻量/标准/高内存），并允许在允许范围内自选 CPU 核数、内存上限与超时时间；采用"前选后验"——前端只展示可选范围与默认值，后端调度器在入队与启动前做硬性上限校验与兜底；每次运行结束把实际生效规格与实际执行的工具/MCP 标识写入运行记录支撑复现对比。
- 顶部 Run Toast / Banner：提示提交成功、阶段切换、完成、失败、超时、OOM 并附详情或日志跳转链接；支持手动关闭与多条上限，常规进度自动淡出，失败/超时/OOM 保留更久或需显式关闭。

二、多租户隔离
- 三级归属体系：Team/Tenant → Project → Personal Workspace；每条任务、工作区快照、局部修改记录、组件与 MCP 登记、产物均绑定明确空间上下文。
- 权限边界：个人空间用于试验与局部调试，项目空间承载共享基线/回归记录/协作资产，团队空间管理成员归属、全局配额与共享组件及 MCP 策略；跨空间访问严格受成员关系与角色权限限制。
- 隔离要求：不同租户与项目的代码改动、临时编译仿真目录、波形日志产物、历史运行记录在路径与存储层相互隔离，防跨空间串读覆盖误删；商业 EDA MCP 地址、鉴权 Token、私有仓库与组件配置按租户或项目作用域管理与脱敏。

三、配额限制
- 维度：并发（同一时刻可并行沙箱任务数，超出进入排队并反馈队列位置或等待原因）、CPU 与 RAM（单任务上限 + 空间级总算力内存天花板，防单次形式化求解或长仿真耗尽宿主机）、时长与超时（单次任务与各阶段默认及最大阈值，达阈值优雅终止或强杀回收并标记超时）。
- 双层校验：提交时做静态合法性与配额预检，调度器分配沙箱前再做实时可用资源与并发槽位校验。
- 超限处理：超过空间或全局上限时前端明确提示最大可用值或按规则自动裁剪，并在运行记录留存"请求配置 vs 实际生效配置"的差异说明。

四、Docker 自动化运维
- 镜像分层与版本标签管理：基础运行环境、开源仿真/形式化/检查工具链、MCP 桥接器、任务执行器打包为标准化镜像，消除宿主机环境漂移。
- 预热与拉取容错：常用镜像预拉取/缓存与健康检查；拉取失败、网络异常或镜像损坏时快速失败并返回明确诊断，不让任务静默挂起。
- 生命周期回收：按任务生效配额（CPU、内存限制、环境变量、只读基线挂载、独立工作区卷）自动创建启动容器，不开放危险特权与多余宿主机暴露；任务结束/超时/异常退出后自动停止销毁容器并回收临时工作区与残留子进程；服务重启或异常恢复时自动扫描清理遗留孤儿容器与过期锁状态。

五、企业身份与工程治理诉求
- 需对接企业账号体系（SSO/OIDC/LDAP），区分角色权限（谁能登记修改 MCP 或组件、谁只能跑任务、谁能看敏感项目），保留关键操作与运行审计日志。
- 内部基线与私有组件接入需清晰的插件/适配器规范与版本管理，避免每次接新模块或新工具都改核心代码。
- 失败可复现：每次运行的输入快照、工具与 MCP 版本、资源上限、退出码、日志与产物稳定归档，并在任务异常中断、镜像拉取失败、MCP 离线时有清晰报错与恢复机制。
- 长尾任务治理：明确的排队机制、超时回收、死锁卡死保护与合理默认资源档位。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q667] jsonl-line 2639  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="平台整改阶段每阶段自动跑测试与验收，无需逐次授权">
用户对 chipdesign-agent「平台整改」（分支 feat/platform-overhaul）的工作方式要求：每阶段自主连续完成，不逐次等确认；阶段结束自行运行 pytest、前端 typecheck/test/build、ruff，并执行该阶段验收（含真实启动/健康检查），无需再次授权。仍然遵守总指令红线：不 push/merge/reset --hard/删分支/add -A，不访问外网，不使用真实密钥，不删除或修改旧表旧列，同一问题连续失败 3 次写入 BLOCKERS.md。临时脚本放 scratch/（已 gitignore），不放证据目录；证据与结论只来自真实执行输出。
</memory>
<memory id="3fa608c0-4aac-4a31-aca8-70f5035155c4" title="镜像不可重建时以派生镜像与运行侧回退解除阻塞">
Conclusion: 解除 BLOCKER-006 采用「运行侧三处回退 + 以现有镜像为基座 docker commit 派生 6.9」的组合，而不是重建镜像；同时**不**顺手修 `build.py` 里宿主模式（isolation=none）下 `g++` 缺失会先抛 ToolNotInstalledError 而走不到 triplet 兜底这条失败路径，只在文档边界里留记。

Rationale (trade-off): 本机只有 cda-eda:6.8 一个镜像，无 ubuntu:24.04 与 eda_tools 基座且 Docker Hub 不可达，`docker build` 客观不可行；而 Dockerfile 已声明的 pydantic 五包可用容器内 pip 补装后 commit 精确复刻，代价是镜像变成不可由 Dockerfile 复现的派生物（必须在 COMPAT/BLOCKERS 显式登记 IMAGE_ID 与派生方式，且旧 Scout 结论不再适用）。第二项取舍是为了保持"产生证据的代码版本"与"仓库里的代码"完全一致：Docker 对照的 54 次仿真全部跑在改动前的探测逻辑上，若在同一轮再改失败分支，证据就与新代码脱钩；该分支只在"宿主仅有 triplet 编译器"这一当前不存在的环境才生效。

Rejected alternatives: (1) 只改 Dockerfile 加 g++/gcc 软链并重建——最干净但网络与基座缺失使其不可执行，会把整段会话卡住；(2) 让 `--trusted` 宿主模式长期替代 Docker——被拒，因为 API/v2 入口 fail-closed 要求隔离，且隔离性本身是需要证明的资产；(3) 立即给 `_tool_version()` 加 catch ToolNotInstalledError 以覆盖 triplet-only 宿主——同样合理但被推迟，理由是避免证据与代码版本错位。

Applicable / expiry conditions: 只要"基座镜像不可得 + 已有可用同族镜像"成立，commit 派生就是正解；一旦网络恢复或工具镜像可构建，必须按 Dockerfile（已含 g++/gcc 软链与 pydantic pin）重建并把默认 tag 回填到 Makefile 与 tests/integration/test_docker_isolation.py，届时本条派生镜像与其不可复现边界同时失效。"不改未被证据覆盖的失败路径"这一取舍，在下一次允许重跑全量对照时应重新评估（届时改完即可立刻用同批资产验证）。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q670] jsonl-line 2643  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 ap
```

## [Q671] jsonl-line 2645  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/task_store.py：实现 VerificationTaskStore，提供 create、get、list_summaries、append_plan 等方法，并通过 ensure_unified_schema() 确保迁移已应用
3. app/verification/task_service.py：实现 VerificationTaskService，封装业务逻辑，包括验证 Plan 是否属于已登记的受管工作流、解析上下文、锁定 Task/Plan 等
4. app/workflow/unified/ runs.py：修改 LogicalRunStore，使其在插入 Run 绑定时，能接收并写入 verification_task_id、verification_plan_version_id 和 verification_plan_checksum 字段
5. app/api/v3/verification_tasks.py：新增薄 Controller，注册 /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks 等 RESTful 路由，处理 Task/Plan 的创建、查询、更新和追加
6. app/api/v3/app.py：在 create_v3_app() 中注册新的 verification_tasks 路由，并注入共享的 VerificationTaskService 实例
7. web/src/api/workspace.ts：扩展 WorkspaceClient，增加 createTask、getTask、listTasks、appendPlan 等方法，以支持前端调用
8. web/src/pages/WorkspaceFlow.tsx：在 RTL Canvas 页面中，添加 Task/Plan 的 UI 控件，包括创建新 Task、选择现有 Task、为 Task 追加 Plan 版本、以及查看关联的 Run 历史
9. 所有后端代码均通过了 pytest 单元测试和 uv ruff 代码检查；前端代码通过了 vitest 测试和 npm typecheck 类型检查

## Related files
- /app/verification/task_models.py
- /app/verification/task_store.py
- /app/verification/task_service.py
- /app/workflow/unified/runs.py
- /app/api/v3/verification_tasks.py
- /app/api/v3/app.py
- /web/src/api/workspace.ts
- /web/src/pages/WorkspaceFlow.tsx

## Notes
- None

## Task overview
completed：Verification Task/Plan 功能已成功集成到 chipdesign-agent v3 架构中。后端实现了完整的领域模型、存储、服务和 API；前端完成了与 RTL Canvas 的无缝联动；所有变更均通过了自动化测试验证。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后派生独立子 Run（子 Run 各自再编译成纯 EDA stage 图）。父 Run 保持 FAILED 结论不变，取消/TTL/后台续跑均由服务端强制（require_csrf + REVIEW_PATCH + fencing token），不依赖调度器状态机。

接线点：新增编排能力时改 app/api/v3/unified_debug.py / unified_patches.py 与服务层，不改 published.py 的 NODE_SPECS 执行域映射；批准后的重验证走 fx.reverify → submission.submit 派生子 Run，谱系落 run_lineage 表。该决策登记于 docs/decisions.md DP-1。适用边界：仅针对 v3 统一链与已发布工作流版本；legacy v2 的一次性 debug 循环不受此约束。
</memory>
<memory id="439a9889-33a5-4953-9f50-171e767ba00b" title="幂等写端点须先回放回执再领域内 CAS 校验实时状态">
Bug class: 幂等写端点在 HTTP 层被"实时状态 If-Match 校验"挡住，导致成功后的原样重试永远读不到回执

Root cause: `app/api/v3/ide_designs.py` 的 apply_import 初版在进领域服务前调用 `current()`，用数据库**当前**草稿版本校验客户端 If-Match；而操作成功后草稿版本必然推进，客户端带着旧 ETag 重试时先撞 412，服务层里"先查幂等回执再 CAS"的逻辑（asset_import.py 中 bind → replay read → CAS 前检）根本执行不到。同类正确模式已在 restore 路由存在：If-Match 绑定的是**请求体自身声明**的期望值（restore_etag 由 payload 构造），真实 DB CAS 放在领域服务内部。

Fix pattern: 写端点若带幂等键，请求 DTO 必须显式携带期
```

## [Q681] jsonl-line 2772  (命中: Canvas)
```text
<system-reminder>
The current system time is Tuesday, December 8, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# 新开发任务：Phase G — Unified FPGA / ASIC EDA Implementation Platform

## 0. 项目背景

当前 ChipDesign 项目已经完成 Phase A–F：Synthesis Adapter Architecture。

已经实现并通过测试：

- SynthesisTarget
- SynthesisRequest
- SynthesisReport
- SynthesisAdapter Protocol
- YosysSynthesisAdapter（ASIC / FPGA）
- Design Compiler Commercial Bridge
- Genus Commercial Bridge
- Vivado Commercial Bridge
- 5 个 Synthesis Profiles
- Tool Probe
- Command Whitelist
- License Availability Check
- 33 项新增综合适配器测试

当前测试基线：

- Backend pytest：2753 passed，1 skipped
- Frontend vitest：764 passed，73 个测试文件

现有综合适配器架构已经完成，本任务不属于 Phase A–F 的返工，而是一个新的开发范围。

## 1. 总体目标

将 ChipDesign 从：

RTL Verification + Synthesis Platform

演进为：

**Unified FPGA / ASIC EDA Implementation Platform**

平台需要支持：

1. RTL Verification
2. FPGA Synthesis
3. FPGA Place & Route
4. FPGA Timing Analysis
5. FPGA Bitstream Generation
6. ASIC Synthesis
7. ASIC Physical Design
8. ASIC Static Timing Analysis
9. ASIC Physical Verification
10. PPA Analysis
11. Commercial EDA Integration
12. Open-source EDA Integration

必须同时支持开源工具链和商业工具链。

目标不是重写 EDA 工具，而是通过统一的 Adapter、Provider、Capability、Flow 和 Artifact 体系管理不同 EDA 工具及其执行过程。

## 2. 总体架构原则

### 2.1 保留现有综合适配器

Phase A–F 是已经完成的基础能力。

禁止：

- 重写 SynthesisAdapter。
- 删除已有 Yosys Adapter。
- 删除 DC / Genus / Vivado Bridge。
- 破坏现有 SynthesisRequest / SynthesisReport。
- 无必要地修改现有 API。
- 重复创建已有 Provider、License、Probe、Whitelist 基础设施。

现有 SynthesisAdapter 应作为新 EDA Implementation Architecture 的一部分继续使用。

### 2.2 引入统一 EDA 执行体系

评估并建立以下职责：

**Provider Adapter**

负责执行环境、资源、进程、远程执行和 License 环境。

**Tool Adapter**

负责具体 EDA 工具的命令生成、参数映射、输入准备、执行、日志解析和产物收集。

**Capability Registry**

描述工具实际支持的能力、阶段、输入、产物、器件、工艺和许可证要求。

**Flow Definition**

定义 FPGA / ASIC 的完整阶段依赖及工具组合。

**Workflow Orchestration**

负责 Stage 依赖、执行状态、失败处理、重试、取消和 Run 生命周期。

**Artifact / Report**

负责产物存储、Manifest、工具证据和指标追溯。

不要将这些职责全部塞入一个通用 Adapter。

## 3. Phase G1：Capability Registry

建立统一的 EDA 工具能力描述体系。

需要支持：

- Tool Identity
- Vendor
- Tool Version
- Tool Category
- Supported Target
- Supported Stages
- Required Inputs
- Produced Artifacts
- Required Constraints
- Supported Device / Process
- License Features
- Provider Compatibility
- Availability Status

需要复用现有：

- Synthesis Profiles
- Tool Probe
- Remote EDA Providers
- License Checks
- Execution Profiles

Capability Registry 必须区分：

1. 工具理论支持的能力。
2. 当前安装版本支持的能力。
3. 当前环境实际可执行的能力。
4. 当前 License 授权的能力。

只有经过实际环境验证的能力才能被标记为当前可执行。

## 4. Phase G2：Flow Definition 与多阶段编排

建立独立的 FPGA Flow 和 ASIC Flow。

Flow Definition 应支持：

- Stage Definition
- Stage Dependency
- Input Artifact
- Output Artifact
- Tool Binding
- Constraint Binding
- Conditional Execution
- Failure Propagation
- Retry Policy
- Execution State
- Flow Version

每个 Stage 必须具有明确输入、输出和执行状态。

需要支持：

- PENDING
- READY
- QUEUED
- RUNNING
- PASSED
- FAILED
- BLOCKED
- SKIPPED
- CANCELLED

BLOCKED 与 FAILED 必须区分。

工具缺失、License 不可用、PDK 缺失、器件不支持时，应在对应阶段返回明确状态，而不是伪造 PASS。

优先复用现有 Workflow Engine、Run、Task、Artifact 和 Report。

## 5. Phase G3：FPGA Implementation Flow

### 5.1 开源 FPGA 链路

实现目标：

Yosys → ABC → nextpnr → Timing Analysis → Bitstream Generation

工具职责：

- Yosys：RTL 综合
- ABC：逻辑优化和映射
- nextpnr：FPGA 布局布线

具体能力必须根据器件和工具版本声明，不能假设所有 FPGA 器件都得到支持。

### 5.2 商业 FPGA 链路

实现目标：

**AMD Xilinx Vivado**

- Elaboration / Analysis
- Synthesis
- Optimization
- Placement
- Routing
- Timing Analysis
- Bitstream Generation

**Intel Quartus Prime**

- Analysis & Synthesis
- Fitter
- Timing Analysis
- Assembler
- Programming File Generation

必须将现有 Vivado Synthesis Bridge 扩展为完整实现流程，而不是重新创建一个重复的 Vivado 综合 Adapter。

Quartus 需要评估并新增独立 Adapter。

### 5.3 FPGA Target Configuration

需要评估：

- Vendor
- Family
- Device / Part
- Pin Constraints
- XDC
- SDC
- Clock Constraints
- I/O Constraints
- Tool Version

### 5.4 FPGA 产物

支持：

- Synt
```

## [Q693] jsonl-line 2889  (命中: Sandbox, Lease)
```text
<system-reminder>
The current system time is Wednesday, December 9, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
# 任务：完善 EDA Agent 执行基础设施（Execution Infrastructure）

## 一、任务目标

当前项目已经实现 Control Plane / Execution Plane 分离架构，具备：

- API Server（FastAPI）
- Worker / Scheduler
- MySQL 元数据管理
- MinIO Artifact 持久化
- ArtifactStore / RegressionStore / ExecutionStore
- Capability Registry
- ToolRegistration
- ExecutionProvider（Local / Remote）
- HostSandboxController
- 一次性 Docker Sandbox
- ImplementationFlow / FlowStage
- RemoteExecutionProvider + MCP Bridge

当前系统已经具备基本的任务执行能力，但尚未形成完整的 Execution Environment Management 和 Sandbox Lifecycle Management。

本次任务不是重构现有架构，而是在现有架构基础上补齐缺失能力。

核心目标：

**将 Sandbox 从一个简单的 Docker Container，升级为具有环境描述、资源配置、安全策略、租约管理、生命周期管理和可追溯性的 Execution Environment。**

## 二、最高优先级约束

在实施之前，必须遵守以下约束：

1. 首先审计现有代码，不允许直接创建替代实现。
2. 不允许重复实现现有 Capability Registry。
3. 不允许重复实现 ExecutionProvider。
4. 不允许破坏 LocalProvider / RemoteProvider 现有接口。
5. 不允许改变现有 ImplementationFlow 和 FlowStage 的业务语义。
6. 不允许将 Agent、API Server、Worker 部署到用户可控制的 Sandbox 中。
7. 不允许将 Docker Socket 暴露给执行容器。
8. 不允许将 MySQL、MinIO、控制面凭据暴露给执行容器。
9. 不允许让用户直接提交任意 Docker 参数、Host Mount 或 Dockerfile 并立即执行。
10. 所有新增功能必须具有独立测试，不能通过删除或弱化现有测试来实现通过。
11. 优先复用现有数据库模型、Repository、Store 和服务层。
12. 保留现有 Docker 一次性执行模式，新增能力必须向后兼容。

## 三、第一阶段：只读架构审计

暂时不要修改代码。

完整审计以下模块：

### 1. ExecutionProvider

检查：

- Protocol 定义
- LocalProvider
- RemoteProvider
- Execution Request / Result
- Provider 注册和选择机制
- Provider 与 Sandbox Controller 的依赖关系

### 2. Sandbox

检查：

- HostSandboxController
- Docker create / start / exec / wait / rm
- 容器资源限制
- Mount 管理
- 网络隔离
- 用户权限
- 超时与异常回收
- 容器异常退出后的状态处理

### 3. Capability Registry

检查：

- Capability 定义
- ToolRegistration
- 工具版本和工具依赖
- Capability 与实际执行环境的映射关系

### 4. 数据持久化

检查：

- Run
- Task
- Execution Attempt
- Sandbox Instance
- Artifact
- Execution Result

判断哪些模型已经存在，哪些模型需要扩展。

### 5. 并发和故障处理

检查：

- Worker 并发执行机制
- Lease / Heartbeat
- 超时处理
- 重试机制
- 重复执行
- 失效实例继续运行
- 旧 Attempt 覆盖新 Attempt 的风险
- Sandbox 清理失败

### 审计输出

形成：

`docs/architecture/execution-infrastructure-audit.md`

必须明确：

- 已有功能
- 缺失功能
- 现有实现位置
- 需要修改的文件
- 需要新增的文件
- 数据模型变化
- API 变化
- 潜在兼容性风险

完成审计后停止，不要自动开始第二阶段。

## 四、第二阶段：Environment Management

在审计结果基础上，设计并实现执行环境管理。

注意：

Capability 和 Environment 是两个不同概念。

Capability 描述工具能做什么。

Environment 描述工具实际运行在哪里、使用什么版本、依赖什么环境。

### 1. Environment Registry

新增或扩展执行环境注册机制。

建议包含：

- environment_id
- name
- description
- runtime_type
- image_reference
- image_digest
- toolchain_manifest
- capability_bindings
- resource_profile_id
- security_profile_id
- version
- status
- created_at
- updated_at

要求：

- 镜像使用不可变 Digest 固定版本。
- Environment 与 Capability 解耦。
- 一个 Environment 可以包含多个 Capability。
- 一个 Capability 可以由不同 Environment 提供。
- 支持环境版本管理。
- 已经执行过的 Run 必须保留实际使用的 Environment 版本。

### 2. Toolchain Manifest

为执行环境建立工具链清单。

例如：

Verilator Environment：

- Verilator 5.050
- Python 3.12
- cocotb
- GNU Make

Formal Environment：

- Yosys
- SymbiYosys
- ABC

要求：

- 工具名称、版本、依赖必须可追溯。
- 不允许只根据镜像 Tag 判断工具版本。
- 不允许运行时自动安装未经审核的依赖。

### 3. Resource Profile

新增资源配置模型。

至少支持：

- CPU quota
- Memory limit
- Memory swap limit
- PID limit
- Disk quota
- Temporary storage limit
- Execution timeout
- Maximum artifact size

资源配置由控制面决定。

用户不能直接传入任意 Docker HostConfig。

### 4. Security Profile

新增安全策略模型。

至少支持：

- read-only root filesystem
- network policy
- Linux capabilities
- no-new-privileges
- seccomp profile
- AppArmor / SELinux profile（运行环境支持时）
- non-root user
- mount allowlist
- device access policy

安全策略必须由服务端可信配置控制。

用户不能通过 API 覆盖安全策略。

## 五、第三阶段：Sandbox Lifecycle Manager

这是本次任务的核心。

将 Sandbox 的生命周期管理从单纯的 Docker 容器创建与删除，提升为统一的执行实例管理。

建议抽象：

SandboxLifecycleManager

SandboxInstance

SandboxLease

SandboxAttempt

### 1. SandboxInstance

管理：

- instance_id
- environment_id
- provider_id
- run_id
- attempt_id
- runtime_instance_id
- status
- created_at
- starte
```

## [Q712] jsonl-line 3022  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3fa608c0-4aac-4a31-aca8-70f5035155c4" title="镜像不可重建时以派生镜像与运行侧回退解除阻塞">
Conclusion: 解除 BLOCKER-006 采用「运行侧三处回退 + 以现有镜像为基座 docker commit 派生 6.9」的组合，而不是重建镜像；同时**不**顺手修 `build.py` 里宿主模式（isolation=none）下 `g++` 缺失会先抛 ToolNotInstalledError 而走不到 triplet 兜底这条失败路径，只在文档边界里留记。

Rationale (trade-off): 本机只有 cda-eda:6.8 一个镜像，无 ubuntu:24.04 与 eda_tools 基座且 Docker Hub 不可达，`docker build` 客观不可行；而 Dockerfile 已声明的 pydantic 五包可用容器内 pip 补装后 commit 精确复刻，代价是镜像变成不可由 Dockerfile 复现的派生物（必须在 COMPAT/BLOCKERS 显式登记 IMAGE_ID 与派生方式，且旧 Scout 结论不再适用）。第二项取舍是为了保持"产生证据的代码版本"与"仓库里的代码"完全一致：Docker 对照的 54 次仿真全部跑在改动前的探测逻辑上，若在同一轮再改失败分支，证据就与新代码脱钩；该分支只在"宿主仅有 triplet 编译器"这一当前不存在的环境才生效。

Rejected alternatives: (1) 只改 Dockerfile 加 g++/gcc 软链并重建——最干净但网络与基座缺失使其不可执行，会把整段会话卡住；(2) 让 `--trusted` 宿主模式长期替代 Docker——被拒，因为 API/v2 入口 fail-closed 要求隔离，且隔离性本身是需要证明的资产；(3) 立即给 `_tool_version()` 加 catch ToolNotInstalledError 以覆盖 triplet-only 宿主——同样合理但被推迟，理由是避免证据与代码版本错位。

Applicable / expiry conditions: 只要"基座镜像不可得 + 已有可用同族镜像"成立，commit 派生就是正解；一旦网络恢复或工具镜像可构建，必须按 Dockerfile（已含 g++/gcc 软链与 pydantic pin）重建并把默认 tag 回填到 Makefile 与 tests/integration/test_docker_isolation.py，届时本条派生镜像与其不可复现边界同时失效。"不改未被证据覆盖的失败路径"这一取舍，在下一次允许重跑全量对照时应重新评估（届时改完即可立刻用同批资产验证）。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指向同一份底层分层集合，磁盘上并不存在多份拷贝；排查镜像"重复"时必须先看 IMAGE_ID 是否相同，只有 IMAGE_ID 不同才可能是真实额外占用。当前唯一在用镜像为 6.9（`backend/.env.local` 的 EDA_DOCKER_IMAGE），6.6/6.8 仅作历史留档。
</memory>
<memory id=
```

## [Q715] jsonl-line 3035  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="4e1fa5c8-76a6-42ff-a6c0-3d539c44c370" title="ChipDesign Agent 项目概述与核心能力">
项目定位：ChipDesign Agent 是芯片 RTL 设计与验证工作台，从自然语言需求和结构化规格出发，管理设计草稿与不可变 Revision，组织 Verification Task/Plan，通过统一 DAG 调度真实 EDA 作业，把原生仿真结果作为可核验证据归档。

当前产品入口：v3 API + Workspace Canvas + 独立 Worker（旧 v2 Runner 已退役）

核心能力模块：
- 设计管理：Draft、CAS 冲突检测、不可变 Revision、历史 Diff
- 验证编排：Design → Verification Task → Plan → Run
- Workspace Canvas：Canvas 2D 设计编辑、Task/Plan 编排
- 统一执行：固定 Workflow/Revision 的 DAG、Job/Attempt/fencing
- 隔离与资源：Docker 受管容器、只读输入、CPU/内存/PID 限制
- 证据与回归：原生 XML 判定、权威 Run Manifest、基线 Regression
- 存储：MySQL 元数据 + MinIO 产物字节 + 本地缓存
- 鉴权：OIDC / local_token / none

安全红线：不伪造仿真结果、工具缺失返回 NOT_INSTALLED、不使用 shell=True、不硬编码密钥

明确边界：非生产签核工具，开源后端链路为演示级（signoff: false）
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q717] jsonl-line 3043  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="1a074125-58de-45e5-a6d7-7f88259e6766" title="统一执行链只能装配在专用 scratch 平台库与同名桶上">
chipdesign-agent v3 的统一执行链（`/overview`、`/runs`、`/results`、提交受管仿真）不是无条件注册的，装配条件由两道反直觉的守卫共同决定，实测证据来自启动失败堆栈：

1. 路由装配开关：`app/api/v3/app.py` 只有在 `cfg.unified_scratch_image_id` 非空时才调用 `register_unified_run_routes` 等统一链注册；未配置时这些端点直接 404（不是 503），前端表现为"页面空白/Page not found"，极易被误判为前端缺陷。
2. 隔离守卫比镜像变量更严：`app/persistence/unified_backup.py` 的 `require_unified_scratch_configuration(..., restore=True)` 要求**平台库本身**的名字匹配 `cda_unified_scratch_<12hex>`（`app/persistence/db_profiles.py` 的 `require_unified_scratch_name`），并且 MinIO 桶必须是同 12 位后缀的 `cda-unified-scratch-<同后缀>`。仅设 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 而把 profile 指向 main/test 会在 `create_v3_app` 阶段抛 ConfigurationError（"统一执行演练只允许专用 scratch 库"/"要求显式身份，且不得启用旧执行入口"），后者还额外要求 `CDA_AUTH_MODE != none` 且 `legacy_api=false`。
3. 耦合点：`CDA_MYSQL_PROFILE` 经 `app/storage/factory.py` 的 `StorageSettings.from_env()` 同时决定平台库、Artifact 索引表与 MinIO 桶三者，因此无法"只把统一链指到 scratch 而平台库仍用 test"——开启统一链等于把整个 v3 平台迁到一个一次性库，实时数据不会出现在界面上。
4. 不可逆性：这类 unified scratch 库在 `app/persistence/platform_db.py` 中被判定为保留演练证据，不提供 db-reset；且 Revision 账本要求先做切换前备份回填（`prepare_unified_inventory` 的备份检查点必须不含 unified 迁移标记），所以顺序必须是 apply base schema → backup → apply unified schema → prepare inventory → create_v3_app。
结论：要在真实开发机上验证统一链，正确做法是另起一次性 MySQL+MinIO 容器与专用命名，而不是改守卫或复用实时库；仓库既有的 scratch 验收脚本均遵循此模式。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后派生独立子 Run（子 Run 各自再编译成纯 EDA stage 图）。父 Run 保持 FAILED 结论不变，取消/TTL/后台续跑均由服务端强制（require_csrf + REVIEW_PATCH + fencing token），不依赖调度器状态机。

接线点：新增编排能力时改 app/api/v3/unified_debug.py / unified_patches.py 与服务层，不改 published.py 的 NODE_SPECS 执行域映射；批准后的重验证走 fx.reverify → submission.submit 派生子 Run，谱系落 run_lineage 表。该决策登记于 docs/decisions.md DP-1。适用边界：仅针对 v3 统一链与已发布工作流版本；legacy v2 的一次性 debug 循环不受此约束。
</memory>
<memory id="f79bde79-c98d-4e7c-90b9-deb1b527295c" title="Verification Task/Plan 领域模型与统一 Run 事务集成">
## Task description
- Core requirement: 在 chipdesign-agent v3 架构上新增 Verification Task/Plan 功能，实现跨多次 Run 的业务聚合与验证计划版本管理
- Task background: 现有设计流程为 Design → Draft → Revision → Run；用户希望将多次 Run 关联到一个长期业务上下文（Task），并支持为同一 Task 创建多个验证计划（Plan），每个 Plan 定义了受管工作流、资源默认值和参数，Run 提交时可选择 Plan 或直接指定参数

## Execution process
1. app/verification/task_models.py：定义 VerificationTaskRecord、VerificationPlanVersionRecord 和 VerificationContext 等核心 Pydantic 模型，使用 CAS 校验确保内容一致性
2. app/verification/ta
```

## [Q718] jsonl-line 3045  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3a38fac5-068f-4e2e-bf40-090f4225e466" title="RunWorkspace 唯一落盘根与 SBY 原生状态只读">
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`；任何新 EDA 工具接入都不得再往 `examples/<design>/sim_build` 或 `examples/<design>/out/coverage-*` 直接写，否则重新引入 replay 与 verify 并发互相污染的缺陷。构建缓存键由 trace / coverage / 隔离模式 / 工具版本四要素组成并落成 `build-key.json`（位于该 build 目录内），覆盖率报告解析从该键回查工具版本而不是重新探测环境。
   - 与沙箱挂载布局的关系：沙箱侧文档中的 `<example>/sim_build`、`<example>/out` 两个可写子挂载是 **H1 之前的历史布局**（Phase 6.5 逃逸测试当时的证据口径）；H1 之后宿主侧产物一律落 scratch/<run_id>，`isolation.py` 的 `sandbox_mount_plan` 随 workspace 走。**可写子挂载的实际取值以调用方传入的 `with_mounts(...)` 入参为准，不是固定层级**：仿真侧传工作区内的 build 目录，而 `app/tools/eda/coverage.py` 传的是整个 run_dir（`CoverageRun.isolation["mounts"]["writable"] == [str(run_dir)]`，仓库根以 read_only=True 挂载）。写测试断言时必须回读调用点，不要照抄旧路径也不要臆测成 build 子目录。改挂载布局时同样以 `sandbox_mount_plan` 的实际入参为准。
2. 形式化结论的唯一来源是 SBY 自己生成的状态与引擎日志：`app/tools/eda/sby.py` 的 status 只做只读解析，文件缺失一律拒绝而不推断、不补造。`app/tools/eda/formal_environment.py` 只提供候选工具组合的显式登记，不代表组合已锁定。SVA 一律用 bind 文件挂接（`examples/<design>/formal/*_sva.sv`），禁止改写被测 RTL 主体。
3. 失败上下文采集点固定在"执行之后、解析 results.xml 之前"（`failure_context.json` 落在 `results_path.parent`），窗口为最近 32 次采样；缺窗口不补造。公开调试上下文 `app/agent/context/debug_context.py` 只能承载中性引用（checksum、版本别名、结构化 ref），bug 名与隐藏测试内容必须在构造阶段就被排除，事后过滤不可靠。

工具类逻辑统一放 `scratch/tools/`，禁止写入 out/ 等证据目录；清理入口 `make clean-scratch` 默认 dry-run + 白名单。
</memory>
<memory id="0634e532-4e9b-4e92-86d4-5bec1bca7b21" title="WSL环境与EDA工具链位置及后端配置注入方式">
项目后端与 EDA 工具链运行在 WSL Ubuntu 环境中（非 Windows 原生），Python 虚拟环境位于 ~/.venvs/cda/，v2 API 服务默认监听 8000 端口、v3 企业 API 监听 8001（前端 Vite dev server 为 5173）。sudo 需要密码、无 NOPASSWD，因此 agent 侧无法非交互执行 apt-get install。make 位于 ~/.local/eda/bin/make，uv 位于 ~/.local/bin/uv，调用时直接用绝对路径。

## 后端启动环境与配置加载
配置来源有两层：进程环境变量优先；同时 app/runtime/env.py 的 load_env_file() 会按 CHIPDESIGN_ENV_FILE 指定路径加载 env 文件（默认指向仓库根 .env 或 ~/.config/chipdesign-agent/ 下的凭据文件，不覆盖已有环境变量，stdout/stderr 只回显被读取的键名不回显值）。实测证据：`make schema-verify PROFILE=test` 输出"已从 .env 读取：CDA_STORAGE_BACKEND, CDA_MYSQL_PROFILE, ... （值不回显）"，说明 .env 会被加载，排查配置未生效时要先确认 CHIPDESIGN_ENV_FILE 指向与键名是否在其中，而不是假定 .env 无效。

## Notes
- 容器内没有 DISPLAY：若工具链迁到 cda-eda 容器内执行，任何需要图形会话的动作都不可用；宿主 WSL 侧虽有 DISPLAY=:0 与 WSLg，但当前仓库没有任何 GUI 启动端点，不要据此论证某个前端按钮可行。
- 原记忆中"缺失的 EDA 图形工具如 gtkwave 需手动安装"已过期：GTKWave 外部查看器集成已于 2026-11-21 整体删除，波形只在浏览器内用自研 canvas 渲染并提供 Download dump。
- 全量 pytest 在 /mnt/c 工作区上跑 21 分钟量级属正常慢 I/O（进程 wchan 可见 p9_client_rpc），不能据此判定死锁；判断前先看终端是否已吐出完整汇总行。
- 标记为有风险的 wsl 命令在 IDE 沙箱内会返回 Wsl/Service/CreateInstance/E_ACCESSDENIED，而同形态只读命令成功，这是沙箱令牌限制而非 WSL 故障。
- 早期"仓库根 .env 不会被加载、改 .env 不影响运行时配置"的表述已作废（见上文配置加载一节），以本条为准。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后
```

## [Q724] jsonl-line 3078  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未
```

## [Q726] jsonl-line 3081  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="d10c870a-0f97-49b2-a55d-dac9565b6da6" title="Docker 沙箱隔离实现清单与 cda-eda 镜像演进链（6.5→6.8→6.9）">
chipdesign-agent 的容器隔离在 Phase 6/6.5 已完整实现并有真实证据：

- `app/runtime/isolation.py`：`probe_docker`（只认真实 `docker info`，退出码 0 且含 Server Version）、`resolve_sandbox`（daemon/CLI/镜像缺失 → 降级 none 并写 reason；`EDA_REQUIRE_DOCKER=1` 时改为抛 IsolationUnavailableError）、`SandboxPlan.wrap`、`install_sandbox`、`sandbox_mount_plan` / `ensure_writable_mounts`。
- `app/runtime/process.py`：ProcessExecutor 新增 `argv_wrapper`，先经白名单校验内层 argv 再包装为 docker run。
- 配置变量真实生效：`EDA_ISOLATION`、`EDA_DOCKER_IMAGE/CPUS/MEMORY/PIDS_LIMIT/REQUIRE`。
- 镜像演进链：6.5（Docker Hub 不可达，以本地镜像为基线 docker cp 宿主导入后 commit）→ 6.8（`docker/Dockerfile` 可复现构建，IMAGE_ID `sha256:ec23ab19df63…`）→ **6.9**（2026-11-20 解除 BLOCKER-006 时由 `cda-eda:6.8` 容器内 `pip install` pydantic 2.14.3 等五包后 `docker commit` 派生，IMAGE_ID `sha256:7de33034f3e0…`，镜像配置复位为 User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work）。6.9 **不是** Dockerfile 可复现产物：本机无 ubuntu:24.04 与 eda_tools 镜像、Docker Hub 不可达，重建未执行；旧 Scout 结论（针对 ec23ab19）不适用 7de33034。
- C++ 编译器别名缺口（BLOCKER-006）：镜像内只有 `x86_64-conda-linux-gnu-g++`。运行时回退三处——whitelist 新增 `cxx.triplet.version` 位点、`build.py` 的 `CXX_PROBES`/`_tool_version()` 通用名优先 triplet 兜底、`simulation.mk` 的 `CXX_FALLBACK`/`CC_FALLBACK` + `export CXX/CC`；`docker/Dockerfile` 另加 g++/gcc 软链供下次重建生效。
- 关键陷阱：宿主 `subprocess.run(timeout=…)` 杀掉 docker CLI 不会终止容器，必须靠容器内 `timeout` 看门狗兜底；Docker Desktop 引擎停止时 WSL 内 `docker info` 的报错是 "command 'docker' could not be found in this WSL 2 distro"（并非 CLI 缺失）。
- 已知残留风险：9p/drvfs 只读只是挂载选项非块设备级；非 rootless（容器 uid==宿主 uid）；重复跑资源类压测可能导致 Docker Desktop 引擎后端退出（BLOCKER-005）。

## Notes
- 2026-11-18 实测：`docker image inspect cda-eda:6.8` 的 `RepoDigests=[cda-eda@sha256:ec23ab19df63…]` 与本机 tag 同值，属本地引用而非远端仓库摘要。
- `cda-eda:6.5` 与 `6.7` 已被 prune；`tests/integration/test_docker_isolation.py` 的 `DEFAULT_IMAGE` 与 Makefile `EDA_DOCKER_IMAGE ?=` 仍固定 6.8，本轮改用 6.9 只在命令行显式覆盖，未改这两处默认值。
- 2026-11-20 实测：本机 `docker images` 列出的全部条目均为 `cda-eda` 仓库的 6.6/6.8/6.9 三个 tag，SIZE 同为 2.8GB 但 IMAGE_ID 只有两个不同值（6.6 与 6.8 同 ID）。即多个 tag 指向同一份底层分层集合，磁盘上并不存在多份拷贝；排查镜像"重复"时必须先看 IMAGE_ID 是否相同，只有 IMAGE_ID 不同才可能是真实额外占用。当前唯一在用镜像为 6.9（`backend/.env.local` 的 EDA_DOCKER_IMAGE），6.6/6.8 仅作历史留档。
</memory>
<memory id="6b974960-6911-4e21-aa54-37defa308694" title="cda-eda容器内工具链路径与Python依赖实测">
chipdesign-agent 的 EDA 容器**内部**运行环境实测事实（2026-11-20，镜像来源与演进链以《Docker 沙箱隔离实现清单与 cda-eda 镜像演进链》为准）：

- 当前生效镜像 `cda-eda:6.9`（IMAGE_ID sha256:7de33034f3e0…）。
- 容器内工具链全部位于 `/opt/eda/env/bin`（PATH 已含）：verilator、make、cocotb-config、python3（3.12.16）、x86_64-conda-linux-gnu-g++ / -gcc；**没有 g++/gcc/cc/c++ 别名**，也没有 `/opt/eda-tools`——镜像内 `/opt` 只有 `eda` 一个子目录。
- 容器内 Python 必须自带 pydantic 才能导入 app 侧模块；6.9 已装齐与 Dockerfile pin 一致的五包：pydantic 2.14.3、pydantic-core 2.50.4、annotated-types 0.8.0、typing-extensions 4.16.0、typing-inspection 0.4.5。缺 pydantic 的表现是容器内 cocotb 导入 `app/models/execution` 报 ModuleNotFoundError，而仿真结果被记为 ERROR / SIMULATION_RE
```

## [Q728] jsonl-line 3102  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8bea52cc-4a3b-4fa5-9bdb-16d2712d7e62" title="Docker 沙箱真实容器验证与逃逸负例测试闭环">
## Task description
- Core requirement: 执行 Phase 6.5「真实 Docker 验证 + 逃逸测试」，用真实容器证据回答 isolation=docker 时沙箱是否真的隔离；禁止用假 CLI/mock/跳过代替。
- Task background: Phase 6 已实现 app/runtime/isolation.py（probe_docker / resolve_sandbox / SandboxPlan.wrap / install_sandbox）与 ProcessExecutor.argv_wrapper，但当时 WSL 内 docker 是 shim、daemon 不可达，BLOCKER-002 保持 OPEN，OK 分支只有桩证据。

## Execution process
1. 环境探测：`docker info` 退出码 0、Server 29.9.3、Docker Desktop 4.99.0、linux/amd64，满足硬性规则 1 的分叉条件后才继续；Docker Hub 不可达（registry-1.docker.io 连接超时），ubuntu:24.04 拉取失败。
2. 镜像构建：以本地 neo4j:5（Debian 13/glibc 2.41）为基线，先 `docker create` + 启动建目录，再 `docker cp` 宿主 `/home/aw/.local/eda` 到容器内同一绝对路径（保 shebang），`docker commit` 得 base，再用 out/Dockerfile.p65 重置 ENTRYPOINT/CMD 并设 HOME/PATH，产出 cda-eda:6.8（sha256:ec23ab19df63…，811,756,196 B）。
3. B 功能验证：在 workers.py 用 `sandbox_mount_plan(...).with_mounts(root=repo_root)` + `ensure_writable_mounts(plan)` 接线；起 uvicorn 后 `/health` 显示 effective=docker、read_only=true，POST /runs 得 PASSED、tests=7 failures=0 skipped=0，docker run 命令行写入 cocotb_log 首行。
4. C 逃逸测试：新增 tests/integration/test_docker_isolation.py（10 例，@pytest.mark.docker）+ tests/integration/docker_checks/{net,write,secrets,privilege,pids,memory,mounts,argv_echo,readonly}.sh，逐项断言网络全失败、挂载外写被拒、敏感文件 MISSING、CapEff=0、fork 触 pids-limit、内存 OOM(137)、只挂仓库根、argv 元字符逐字透传。
5. 发现并修复真实缺陷：宿主 subprocess.run 超时只终止本地 `docker` CLI 进程，容器由 daemon 托管会继续运行并向 bind 挂载目录写入——实测 kill 后 `docker ps` 仍显示 Up；改为 wrap 时前缀 `timeout --signal=KILL <timeout_s+5>s`，process.py 的 ArgvWrapper 签名扩为 (argv, cwd, timeout_s)，同步更新 test_process_wrapper.py 的 lambda。
6. D 加固：仓库根改只读 bind + sim_build/out 两个可写子挂载（挂载前必须 mkdir，否则 docker 以 root 创建目录）；app/api/app.py 的 /health 复用同一份 mount plan；只读根下 waves 在 cocotb_runner.py 追加 `SIM_ARGS=--trace-file=<sim_build>/dump.vcd`。
7. C-6 断言两次修正：初版按 `$2==p || index($2,p"/")` 过滤漏掉子挂载；WSL 下父目录存在但仅含通往挂载点的名字，故改为断言 PARENT_LIST/HOST_HOME_LIST 只允许那一个中间目录名。
8. F 收尾：`pytest tests -q` 488 passed（exit 0）；第一次 `make verify` exit 0；文档/换行修正后复跑 make verify 变红（3 failed, 485 passed），根因是 Docker Desktop 引擎后端 com.docker.backend.exe 退出、`docker info` 退出码 1，非隔离失效；据此给 `_run` 增加 `_fail_if_daemon_lost`（exit 125 或 daemon 报错时显式 pytest.fail 而非空 stdout 断言失败），并新建 BLOCKER-005。

## Related files
- /app/runtime/isolation.py — with_mounts/sandbox_mount_plan/ensure_writable_mounts/容器内 timeout 看门狗
- /app/runtime/process.py — ArgvWrapper 三参签名并传入 timeout_s
- /app/api/workers.py — 沙箱挂载布局接线
- /app/api/app.py — /health 复用真实 mount plan
- /app/tools/eda/cocotb_runner.py — 沙箱内 waves 改写 trace-file
- /tests/integration/test_docker_isolation.py — 10 项逃逸负例
- /tests/integration/docker_checks/*.sh — 容器内探测脚本
- /out/Dockerfile.p65 — 镜像 ENTRYPOINT/CMD 重置
- /docs/security.md — §8.5 真实容器证据与残留风险
- /PROGRESS.md — Phase 6.5 章节

## Notes
- 不能假定 daemon 在整个 CI 周期在线：重复跑资源类压测（fork 到 pids-limit、容器内分配超 memory、超时杀主进程）后引擎可能整体退出，使后续 docker 用例以 connect EOF 变红；汇报必须区分"隔离失效"与"基础设施掉线"。
- 判定"本次是否真跑了 docker 测试"需要三条独立证据：`-m docker` 选中并通过数、全量日志 grep skipped = 0、运行期间证据文件被追加容器内原始输出。
- 所有 A–F 结论只写入 out/p65_docker_evidence.log（append-only），未把失败的中间轮次删改成"通过"。
- 本条正文是 Phase 6.5 历史快照，其中环境值已过期：步骤 1 记录的 Server 28.3.2 / Docker Desktop 4.44.3 已被实测取代，当前为 Server 29.9.3 / Client 29.9.3 / Desktop 4.99.0（containerd b7a25261e029…、runc v1.5.2-0-g29dd3dc2）。步骤 2 产出的 cda-eda:6.5（sha256:97ab27db…）也已不是当前生效镜像；现行为 cda-eda:6.8 且因镜像被 prune 后重建，IMAGE_ID 为 sha256:ec23ab19df63…（≠ 原 6.8 的 sha256:9e2a3a91…），RepoDigests 为空。
- 环境升级后 BLOCKER-005 的"未复现（8 
```

## [Q732] jsonl-line 3118  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task 
```

## [Q733] jsonl-line 3125  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="37e5ce14-8bc1-4141-9934-029eac2704f2" title="能力端点删除后的前端死契约清理接线清单">
波形查看器能力通道删除后的落地纪律（判定标准与理由以 IMMUTABLE 决策《删除服务端 GTKWave 打开端点，只保留下载》为准）：

1. **按钮可用性的接线位置**：凡依赖后端进程或环境的按钮，可用性只能由服务端探测决定，前端一律经 API 端点取值，不得在组件里硬编码功能入口。
2. **删干净而非置灰**：某条远程链路对真实用户无价值时，整条删除——端点 + 前端按钮 + 类型定义 + 白名单条目 + 安装脚本五处缺一不可；保留并加一句"如实提示"已试行一轮并判定为无效复杂度。
3. **死契约清理清单**：删除后必须同步清 `web/src/api/client.ts` 与 `web/src/types.ts` 中对应的调用函数、请求/响应类型与枚举成员，否则留下无使用者的死契约，后续改动会误以为该能力仍在。
4. **禁止实现的探测形态**：不得用"跳转自定义协议后失焦 / 超时"这类启发式冒充本机安装检测结果。

现状基线：`/v2/viewers`、`POST /v2/runs/{id}/waveform/open` 已于 2026-11-21 整体删除，波形卡片只保留 `Download dump`，当前项目不存在任何能力位探测通道。若要重新引入 GUI 端点，须先满足《GUI工具端点重新引入的安全闸门与白名单规范》的默认关闭闸门前提。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后派生独立子 Run（子 Run 各自再编译成纯 EDA stage 图）。父 Run 保持 FAILED 结论不变，取消/TTL/后台续跑均由服务端强制（require_csrf + REVIEW_PATCH + fencing token），不依赖调度器状态机。

接线点：新增编排能力时改 app/api/v3/unified_debug.py / unified_patches.py 与服务层，不改 published.py 的 NODE_SPECS 执行域映射；批准后的重验证走 fx.reverify → submission.submit 派生子 Run，谱系落 run_lineage 表。该决策登记于 docs/decisions.md DP-1。适用边界：仅针对 v3 统一链与已发布工作流版本；legacy v2 的一次性 debug 循环不受此约束。
</memory>
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探测是两段式而非一次完成：`EdaProviderService.start_connection_test()` 返回的是**派发瞬间**的 RUNNING 占位记录（其 `findings` 为 None），即使默认 dispatcher 是同步 inline 执行、数据库里那一行已终结，返回值也不会刷新。要拿终态必须再调 `run_connection_test(scope, probe_id)`（对已终结探测是幂等重放，source 标记为 replay）。因此任何"注册→探测→批准"链路都要写成两步，且 `approve` 只接受已终结探测的 result_checksum。

2. 治理对象的层级是硬约束：`EndpointApproval` 的作用域只允许团队级或项目级，传 workspace 级 ResourceScope 会在 **模型构造期** 直接 ValidationError（不是运行期授权失败）。而 `platform_registry_entries` 主键是 (tenant_id, entry_id) 不含 scope_key——同一租户下重复用固定 entry_id 建条目会撞主键，所以按作用域反复建夹具时必须给 entry_id/provider_id 加唯一后缀；`provider_version_id` 由 uuid4().hex 生成，正好满足下游 StableId 的 ^[0-9a-f]{32}$ 约束，测试里自造 "pv-xxx" 形式会让远程回执构造失败。

3. 本地与远程执行证据分属两张账：远程回执表 platform_execution_receipts 在存储层直接拒绝携带 container_execution_id 的回执（本地容器身份属于 platform_unified_tool_executions 台账，一个 attempt 的全部工具调用共享同一 container_execution_id/image_id/trace_sha256，只有 command_key 逐次不同）；`execution_store.container_ledger()` 即从该台账投影 LocalContainerReceipt，台账为空就明确失败，绝不用假 container ID 通过旧的发布门禁。同时 `ExecutionReceiptRow` 的 remote_job_id 允许为空（submit/recover 前置动作尚无作业身份），非 submit/recover 动作在无作业身份时被拒。

适用于 app/verification/{provider,execution}_{models,store,service}.py 及其 API/测试接线；不适用于 legacy v2 一次性 docker run 路径。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs 
```

## [Q734] jsonl-line 3126  (命中: 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`、`ide_designs.py`、`ide_projects.py`），导出 `register_xxx_routes(app, ...)`，在 `create_v3_app` 内按统一链装配条件依次调用注册。辅助函数的复用策略以无循环导入为前提：当同层模块（如 `designs.py`）已导出 `_authorize`/`_scope_id`/`_workspace_scope` 且不构成回环时，新模块可直接 import 复用（`ide_designs.py`、`ide_projects.py` 即如此）；只有会形成 import 环时才在模块内自带本地副本。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。注意角色可绑层级矩阵：PROJECT_ADMIN 只能绑 project 级作用域，绑到 workspace 级会报 InvalidRequestError。
4. 平台表：DDL 集中在 `app/persistence/platform_db.py` 建表清单与 `app/persistence/asset_schema.py` 声明式迁移，由 `ensure_schema()`/`ensure_unified_schema()` 幂等补齐；加列要同步写入方与读取方，长度必须容纳真实取值。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后派生独立子 Run（子 Run 各自再编译成纯 EDA stage 图）。父 Run 保持 FAILED 结论不变，取消/TTL/后台续跑均由服务端强制（require_csrf + REVIEW_PATCH + fencing token），不依赖调度器状态机。

接线点：新增编排能力时改 app/api/v3/unified_debug.py / unified_patches.py 与服务层，不改 published.py 的 NODE_SPECS 执行域映射；批准后的重验证走 fx.reverify → submission.submit 派生子 Run，谱系落 run_lineage 表。该决策登记于 docs/decisions.md DP-1。适用边界：仅针对 v3 统一链与已发布工作流版本；legacy v2 的一次性 debug 循环不受此约束。
</memory>
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探测是两段式而非一次完成：`EdaProviderService.start_connection_test()` 返回的是**派发瞬间**的 RUNNING 占位记录（其 `findings` 为 None），即使默认 dispatcher 是同步 inline 执行、数据库里那一行已终结，返回值也不会刷新。要拿终态必须再调 `run_connection_test(scope, probe_id)`（对已终结探测是幂等重放，source 标记为 replay）。因此任何"注册→探测→批准"链路都要写成两步，且 `approve` 只接受已终结探测的 result_checksum。

2. 治理对象的层级是硬约束：`EndpointApproval` 的作用域只允许团队级或项目级，传 workspace 级 ResourceScope 会在 **模型构造期** 直接 ValidationError（不是运行期授权失败）。而 `platform_registry_entries` 主键是 (tenant_id, entry_id) 不含 scope_key——同一租户下重复用固定 entry_id 建条目会
```

## [Q738] jsonl-line 3174  (命中: 不要删, 不动, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `docker image inspect` 失败时走 `pytest.skip`，skip 不影响退出码，只有显式设 `CDA_STRICT_CI=1` 时才由 `tests/conftest.py` 的会话收尾钩子提升为失败——默认调用路径（裸 pytest、不经 make）拿不到严格模式，于是 C-1..C-7 逃逸断言全部不执行仍 exit 0。② 在 fixture/setup 阶段用 `print(..., file=sys.stderr)` 打警告，pytest 默认捕获 setup 期输出，`-q` 下且用例最终 skip/pass 时不会回放，实测横幅出现次数为 0。

Fix pattern: ① 把"基础设施缺失"从 skip 改成抛专用故障异常并映射到独立退出码（本项目 InfrastructureFault → 69），使"没跑"与"跑过且通过"在退出码上可区分；只保留一个显式跳过开关，并在会话级钩子（`pytest_sessionfinish`）里打印醒目横幅 + 把跳过原因写进 skip reason，保证 `-q` 下也可见；同时用 `EDA_DOCKER_IMAGE ?= <tag>` + `export` 在 Makefile 固定默认值，避免依赖开发者记得导出变量。② 需要"必须被人看见"的输出不要放 fixture，改放 conftest 的会话收尾钩子或写入 append-only 证据文件。

Reusable lesson: Don't 用 `pytest.skip` 表达"环境/镜像/凭据缺失"，因为 CI 与本地都会把它读成绿色从而静默丢掉整组安全断言；instead 归到独立的"基础设施故障"退出码，并把跳过做成需显式开关 + 会话级可见提示。判定"本次是否真跑了这组用例"要三条独立证据同时成立：带 marker 的收集数与通过数、全量日志中该文件 skipped 计数为 0、运行期间证据文件被追加容器内原始输出。另注意别把文档/注释写成"缺失也会失败不会静默跳过"这类未实测的断言——本轮就是先实测出 skip+exit 0 才发现该注释失实。适用于任何以 skip 处理外部依赖缺失的集成测试前置检查；不适用于按设计就该跳过的场景（如缺可选特性开关的用例分组）。
</memory>
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="68e9094d-298d-4cf2-a518-cee306eb833a" title="ruff通过uv tool run调用而非venv安装">
chipdesign-agent 项目的静态检查 ruff **不装在项目 venv**（`~/.venvs/cda/bin/ruff` 与 `python -m ruff` 都报不存在），而是走 Makefile §lint 定义的 `RUFF ?= uv tool run --offline ruff`（uv 工具缓存，当前 0.17.5）。另外 WSL 内根本没装 make（`bash -lc` 也报 command not found）。正确调用方式：`/home/aw/.local/bin/uv tool run --offline ruff check app tests`，实测输出 `All checks passed!`。判断工具是否可用前应先确认其真实入口路径，不要因 venv 里没有就断定环境缺失。（来源：Bash）
</memory>
<memory id="907d4338-1c9d-484a-8ed2-664673c2f48d" title="界面区块为空时端点到渲染可达性的四层定界流程">
前端页面"某个列表/区块为空"时，禁止直接归因于持久化或后端能力缺失，必须按以下四层各自取证后再下结论：

1. **端点存在性**：对运行中的服务直接请求该页面所调用的接口。返回 404 表示**当前进程没有这条路由**——最常见成因是代码已新增端点但服务未重启加载，属部署态问题，与数据、存储后端均无关。此时应改代码之外的动作（重启服务）而非查数据库。
2. **数据落盘性**：同时请求同资源的既有细粒度接口（如单 run 的产物列表）。若返回 200 且有内容，即证明数据已持久化，可直接排除"没存进去"。
3. **配置生效性**：读 /v2/health 回显的 storage 等模式字段确认实际启用了哪条后端。此项与第 1 项是**互相独立的两件事**，不得合并成"因为没启用 MySQL/MinIO 所以列表空"。
4. **前端渲染可达性**：定位前端消费该数据的组件及其类型/预览白名单（如 waveform 只在 trace_format=vcd 时产出 artifact）。页面不显示可能只是没有对应渲染分支而非没有数据，跳过此步会把功能边界误判成缺陷。

配套纪律：有副作用的命令（kill/写系统路径）在 IDE 沙箱内报 `Wsl/Service/CreateInstance/E_ACCESSDENIED` 而同形态只读命令成功时，按权限不足申请跳出沙箱
```

## [Q742] jsonl-line 3204  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 ap
```

## [Q743] jsonl-line 3205  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f8719062-7260-4073-a27b-080dde73effd" title="开发机存储容器数据落宿主 bind mount 且需显式启动恢复">
chipdesign-agent 开发机的持久化存储实际落点（`docker inspect cda-storage-mysql cda-storage-minio -f '{{json .HostConfig.Binds}}'` 实测）：

- 真实库数据不在 Docker 卷里，而是 Ubuntu 侧的宿主目录 bind mount：`/home/aw/.local/share/chipdesign-agent/storage/mysql:/var/lib/mysql`、`.../storage/minio:/bitnami/minio/data`；MySQL 还只读挂了仓库内 `docker/mysql/init/01-schemas.sql` 与 `10-apply-passwords.sh` 两个初始化脚本。实测该目录占用 mysql 238M / minio 158M。
- 因此同名具量卷 `cda-storage-mysql-data`（217.5 MB）、`cda-storage-minio-data`（9.75 MB）是改用 bind mount 之前的遗留副本，自建立起不再被任何容器引用，删除它们不影响当前运行数据——但判断前必须逐容器核对 Mounts，不能凭卷名推断归属。
- 这两个 storage 容器的 restart policy 是 unless-stopped，但 Docker Desktop/WSL 重启后仍可能以 Exited 遗留（本轮实测 `Exited (127)`），需显式 `docker start cda-storage-mysql` 并用 health 轮询确认 healthy 后才能跑 storage_docker 标记的集成用例。
- Ubuntu 发行版盘经 `wsl --manage Ubuntu --set-sparse true` 转为稀疏后，其 `/` 挂载本身带 discard，后续删除会逐步自动回收宿主空间；未转稀疏前 `fstrim` 不会改变宿主分配量。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q745] jsonl-line 3208  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探测是两段式而非一次完成：`EdaProviderService.start_connection_test()` 返回的是**派发瞬间**的 RUNNING 占位记录（其 `findings` 为 None），即使默认 dispatcher 是同步 inline 执行、数据库里那一行已终结，返回值也不会刷新。要拿终态必须再调 `run_connection_test(scope, probe_id)`（对已终结探测是幂等重放，source 标记为 replay）。因此任何"注册→探测→批准"链路都要写成两步，且 `approve` 只接受已终结探测的 result_checksum。

2. 治理对象的层级是硬约束：`EndpointApproval` 的作用域只允许团队级或项目级，传 workspace 级 ResourceScope 会在 **模型构造期** 直接 ValidationError（不是运行期授权失败）。而 `platform_registry_entries` 主键是 (tenant_id, entry_id) 不含 scope_key——同一租户下重复用固定 entry_id 建条目会撞主键，所以按作用域反复建夹具时必须给 entry_id/provider_id 加唯一后缀；`provider_version_id` 由 uuid4().hex 生成，正好满足下游 StableId 的 ^[0-9a-f]{32}$ 约束，测试里自造 "pv-xxx" 形式会让远程回执构造失败。

3. 本地与远程执行证据分属两张账：远程回执表 platform_execution_receipts 在存储层直接拒绝携带 container_execution_id 的回执（本地容器身份属于 platform_unified_tool_executions 台账，一个 attempt 的全部工具调用共享同一 container_execution_id/image_id/trace_sha256，只有 command_key 逐次不同）；`execution_store.container_ledger()` 即从该台账投影 LocalContainerReceipt，台账为空就明确失败，绝不用假 container ID 通过旧的发布门禁。同时 `ExecutionReceiptRow` 的 remote_job_id 允许为空（submit/recover 前置动作尚无作业身份），非 submit/recover 动作在无作业身份时被拒。

适用于 app/verification/{provider,execution}_{models,store,service}.py 及其 API/测试接线；不适用于 legacy v2 一次性 docker run 路径。
</memory>
<memory id="d80defbf-62da-4a95-828d-0b362fbf85da" title="编排节点不进统一EDA调度器由服务链与子Run实现">
chipdesign-agent 双画布 v3 中，Verification Workflow Canvas 的编排类节点（WorkflowNodeKind.AGENT_DEBUG / RTL_PATCH / REVERIFICA / ANALYSIS）不进入统一 EDA 调度器：app/workflow/unified/published.py 的 compile_published_workflow 在编译期显式拒绝这些节点类型，这是有意的架构边界而非缺陷，不得靠删除该拒绝来"打通 DAG"。

原因链：统一执行器的 StageKind/StageState/Workflow 是真实容器作业派发层（lint/simulation/formal/synthesis/netlist，产物为 results.xml 等原生证据），而编排语义由独立服务链实现——DebugService（app/verification/debug_service.py + debug_store.py 持久账本）、PatchService/PatchStore 的提案 CAS 审批、审批通过后派生独立子 Run（子 Run 各自再编译成纯 EDA stage 图）。父 Run 保持 FAILED 结论不变，取消/TTL/后台续跑均由服务端强制（require_csrf + REVIEW_PATCH + fencing token），不依赖调度器状态机。

接线点：新增编排能力时改 app/api/v3/unified_debug.py / unified_patches.py 与服务层，不改 published.py 的 NODE_SPECS 执行域映射；批准后的重验证走 fx.reverify → submission.submit 派生子 Run，谱系落 run_lineage 表。该决策登记于 docs/decisions.md DP-1。适用边界：仅针对 v3 统一链与已发布工作流版本；legacy v2 的一次性 debug 循环不受此约束。
</memory>
<memory id="37e5ce14-8bc1-4141-9934-029eac2704f2" title="能力端点删除后的前端死契约清理接线清单">
波形查看器能力通道删除后的落地纪律（判定标准与理由以 IMMUTABLE 决策《删除服务端 GTKWave 打开端点，只保留下载》为准）：

1. **按钮可用性的接线位置**：凡依赖后端进程或环境的按钮，可用性只能由服务端探测决定，前端一律经 API 端点取值，不得在组件里硬编码功能入口。
2. **删干净而非置灰**：某条远程链路对真实用户无价值时，整条删除——端点 + 前端按钮 + 类型定义 + 白名单条目 + 安装脚本五处缺一不可；保留并加一句"如实提示"已试行一轮并判定为无效复杂度。
3. **死契约清理清单**：删除后必须同步清 `web/src/api/client.ts` 与 `web/src/types.ts` 中对应的调用函数、请求/响应类型与枚举成员，否则留下无使用者的死契约，后续改动会误以为该能力仍在。
4. **禁止实现的探测形态**：不得用"跳转自定义协议后失焦 / 超时"这类启发式冒充本机安装检测结果。

现状基线：`/v2/viewers`、`POST /v2/runs/{id}/waveform/open` 已于 2026-11-21 整体删除，波形卡片只保留 `Download dump`，当前项目不存在任何能力位探测通道。若要重新引入 GUI 端点，须先满足《GUI工具端点重新引入的安全闸门与白名单规范》的默认关闭闸门前提。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q748] jsonl-line 3211  (命中: Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="a5220ab5-99e3-4ad4-9608-03f4bd2c7a3f" title="沙箱模式工具核对与 env 传递的两类静默失效">
## Bug class
在 chipdesign-agent 的 Docker 沙箱（isolation: docker）里接入"工具只存在于镜像内"的 EDA Runner 时，两类"看起来做了其实没做"的静默失效：宿主侧文件存在性核对恒为假；靠环境变量向容器传参实际不生效。

## Root cause
1. `app/tools/eda/orfs.py` 的 `OrfsRunner.run()` 用宿主侧 `path.is_file()` 核对 ORFS 工具，而 ORFS 只装在 `openroad/orfs:latest` 镜像内、宿主没有 `/OpenROAD-flow-scripts`，沙箱模式下必然得到假 `NOT_INSTALLED`（且不驱动任何阶段，表现得像工具没装）。
2. `app/runtime/isolation.py` 的 `SandboxPlan.wrap()` 构造 `docker run` 时只包 argv、不加 `-e`；`ProcessExecutor.run()` 把 `env` 只写进宿主 subprocess 环境，因此白名单里登记的 `env=("OPENROAD_EXE","YOSYS_EXE")` 进不了容器。ORFS 仍能跑通只是因为 `flow/scripts/variables.mk:126/144` 的 `export OPENROAD_EXE ?= $(abspath $(FLOW_HOME)/../tools/install/...)` 默认值恰好与 `orfs_tool_paths` 同一布局。

## Fix pattern
- 核对必须在执行位置做：新增白名单命令 `orfs.tool_probe`（`test -f` / `-d`，`positional_pattern` 限定安装目录内路径），`_probe_execution_site()` 按 `executor.sandboxed` 分流——宿主模式看本地文件系统，沙箱模式进容器判定；探测失败不驱动任何阶段。
- 需要跨容器边界传参时改用 argv（如 make 命令行变量 `VAR=value`）或依赖容器内默认值，不要依赖 env；并把"env 是否真的进容器"作为接线前提实测一次。

## Reusable lesson
接入任何"工具只存在于沙箱镜像内"的 Runner 前，先回答两个问题：(a) 我核对工具存在的方式在执行位置成立吗？(b) 我传给工具的参数真的穿过了容器边界吗？两者在宿主/沙箱双模式下答案不同，用假执行器（`sandboxed=False`）的单测覆盖不到，必须有一次真实容器 E2E 才能暴露。适用边界：chipdesign-agent 的 `app/tools/eda/*` Runner 与 `app/runtime/isolation.py` 沙箱装配；不适用于纯宿主（isolation: none）执行。
</memory>
<memory id="a634c312-f040-4662-a865-937adaceee2b" title="v2 API 启动命令与 EDA_ISOLATION fail-closed 约束">
启动 chipdesign-agent v2 API：`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9 CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 make v2-serve PYTHON=~/.venvs/cda/bin/python`（WSL 下从 /mnt/c/... 仓库根执行；make 位于 ~/.local/eda/bin/make）。关键点：

① 隔离模式由进程启动时的环境变量固定，无法从外部注入，改配置只能重启进程；API 提交恒按不可信输入处理，未设 `EDA_ISOLATION=docker` 时 health 显示 `isolation.effective=none`，此时 `POST /v2/runs` fail-closed 返回 503，而 Dashboard/Runs 只读页面仍正常。
② Docker 镜像必须用 `cda-eda:6.9`，`cda-eda:6.8` 缺 pydantic 会在 docker 仿真时报 ModuleNotFoundError。
③ CORS 生效验证：带 Origin 发 OPTIONS 预检应返回 200 且含 access-control-allow-origin/methods，实际 GET 响应还应 expose X-Artifact-Checksum/X-Artifact-Version/X-Export-Package。注意 CORS 变量必须作为**进程环境变量**传入，写进仓库根 .env 不会被读取（成因见「LLM 环境变量、凭据目录与多来源切换」）。
④ 请求体 `options.trace_format` 默认 `none`（不产波形），须显式传 `"trace_format":"vcd"` 才生成 dump.vcd；传 `fst` 触发 UnsupportedToolError 使该次运行失败。
⑤【阶段四修正】运行状态库已从 SQLite(runs/v2/api.sqlite3) 迁移到 MySQL platform_runs，CHIPDESIGN_V2_STATE_DB 不再被读取，重启不再对旧 SQLite 做 INTERRUPTED 标记；MySQL 侧的遗留活动记录恢复语义以新代码为准，引用本条时勿再假定存在 SQLite 状态副作用。
</memory>
<memory id="54fc5988-e280-45f2-9407-ed65a2ee957a" title="同源边缘入口端口与本机存储迁移现状缺口">
chipdesign-agent 同源边缘入口（`scripts/serve_web.py --dist web/dist`）的实时接线状态与已知环境缺口（本轮启动与浏览器实测得出）：

- 三件套端口：v2 API 127.0.0.1:8000、v3 企业 API 127.0.0.1:8001、同源前端边缘 127.0.0.1:8080；边缘用 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` 决定反代目标，未配置的一侧返回 JSON 503 而不是 SPA。
- 存储容器不在 compose 的 restart 策略保护内：Docker Desktop 重启后 `cda-storage-mysql` 会以 Exited(128) 遗留，必须显式 `docker start cda-storage-mysql`（minio 通常自动恢复），否则 v3 在 ensure_schema 阶段 fail-closed。
- 本机 MySQL 迁移现状不对称：`cda_test` 有 66 张 `platform_*` 表并含 phase13 设计表，`cda_main` 只有 36 张且缺 `platform_designs` 等设计表，`cda_scratch` 为空库。因此 `.env` 里的 `CDA_MYSQL_PROFILE=main` 会让 v3 启动直接失败，实时验证需临时改用 test profile。
- 前端外壳对 v2 健康的依赖（本轮已修）：`web/src/components/TokenGate.tsx` 原先只要 `/v2/health` 失败就用 "Cannot reach the API" 替换整个 SPA，导致不含 v2 上游的实例连 `/login` 与 `/workspaces/*` 都进不去；现改为 v2 与 v3 双双不可达才拦截，v3 可达时放行由各自页面自报错。
- 一次性隔离实例可另占端口（如 8100
```

## [Q770] jsonl-line 3350  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="07b57414-0d6a-4863-bff3-632e536c46e1" title="v3 企业层的装配根与分域路由接线骨架">
chipdesign-agent 的企业 v3 层是独立于 v2 的装配根，新增能力必须按以下接缝接入，不能往 app.py 里继续堆路由：

1. 装配根：`app/api/v3/app.py` 的 `create_v3_app()` 构造 `EnterpriseContext`（字段 database / settings / directory / spaces / sessions / authz / oidc / tokens / artifacts / legacy）并挂到 `app.state`；`app/api/v3/deps.py` 的 `get_context(request)` 是唯一取用入口，路由通过闭包依赖拿 context。
2. 分域路由模板：每个能力域一个模块（已存在 `execution.py`、`registry.py`、`protocols.py`、`canvas.py`、`ide_designs.py`、`ide_projects.py`），导出 `register_xxx_routes(app, ...)`，在 `create_v3_app` 内按统一链装配条件依次调用注册。辅助函数的复用策略以无循环导入为前提：当同层模块（如 `designs.py`）已导出 `_authorize`/`_scope_id`/`_workspace_scope` 且不构成回环时，新模块可直接 import 复用（`ide_designs.py`、`ide_projects.py` 即如此）；只有会形成 import 环时才在模块内自带本地副本。
3. 身份与授权链：所有非公开端点先经 `require_csrf`（Cookie 会话写操作必须带 X-CSRF-Token），再 `context.authz.authorize(principal, scope, Action.X, target_type=...)`；Action→MIN_ROLE 的唯一来源是 `app/security/authorization.py` 的 `MIN_ROLE`，加新动作必须同时补 `AUDITED_ACTIONS`，否则审计静默缺失。注意角色可绑层级矩阵：PROJECT_ADMIN 只能绑 project 级作用域，绑到 workspace 级会报 InvalidRequestError。
4. 平台表：DDL 集中在 `app/persistence/platform_db.py` 建表清单与 `app/persistence/asset_schema.py` 声明式迁移，由 `ensure_schema()`/`ensure_unified_schema()` 幂等补齐；加列要同步写入方与读取方，长度必须容纳真实取值。
5. 产物读写一律经 `app/storage/scoped.py` 的 ScopedArtifactStore，run 命名空间为 `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`；`JobRecord.request` 等于落库 `request_json["payload"]`，跨模块取作业参数必须以该解析路径为准。
6. 企业模式关停无 Scope 入口：`app/api/v3/serve.py` 只装配 v3 且要求 CDA_PLATFORM_MODE=enterprise，`legacy_api=True` 时直接抛 ConfigurationError fail-closed。
7. 前端对应接缝：v3 客户端集中在 `web/src/api/enterprise.ts`（同源 Cookie + credentials include，CSRF 令牌取自 GET /api/v3/auth/session），组件按域放 `web/src/components/<domain>/`，展示规则抽成 `web/src/lib/*.ts` 纯函数以便单测。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q773] jsonl-line 3360  (命中: ResourceLease, Sandbox, Lease)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
</user_query>
```

## [Q774] jsonl-line 3361  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="4e1fa5c8-76a6-42ff-a6c0-3d539c44c370" title="ChipDesign Agent 项目概述与核心能力">
项目定位：ChipDesign Agent 是芯片 RTL 设计与验证工作台，从自然语言需求和结构化规格出发，管理设计草稿与不可变 Revision，组织 Verification Task/Plan，通过统一 DAG 调度真实 EDA 作业，把原生仿真结果作为可核验证据归档。

当前产品入口：v3 API + Workspace Canvas + 独立 Worker（旧 v2 Runner 已退役）

核心能力模块：
- 设计管理：Draft、CAS 冲突检测、不可变 Revision、历史 Diff
- 验证编排：Design → Verification Task → Plan → Run
- Workspace Canvas：Canvas 2D 设计编辑、Task/Plan 编排
- 统一执行：固定 Workflow/Revision 的 DAG、Job/Attempt/fencing
- 隔离与资源：Docker 受管容器、只读输入、CPU/内存/PID 限制
- 证据与回归：原生 XML 判定、权威 Run Manifest、基线 Regression
- 存储：MySQL 元数据 + MinIO 产物字节 + 本地缓存
- 鉴权：OIDC / local_token / none

安全红线：不伪造仿真结果、工具缺失返回 NOT_INSTALLED、不使用 shell=True、不硬编码密钥

明确边界：非生产签核工具，开源后端链路为演示级（signoff: false）
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="3a38fac5-068f-4e2e-bf40-090f4225e466" title="RunWorkspace 唯一落盘根与 SBY 原生状态只读">
chipdesign-agent 在 H1/Phase 9/11 改造后确立三条只在实际改动时才会暴露的结构约束：

1. 运行产物的唯一落盘根是 `app/runtime/workspace.py` 的 `RunWorkspace.create()`（scratch/<run_id>，run_id 并发安全），暴露 `workspace.path` / `build_dir(key)`。`app/tools/eda/cocotb_runner.py` 必须走 `executor.for_workspace(workspace.path)` 并把 `SIM_BUILD` 指到 `workspace.build_dir(key)`；任何新 EDA 工具接入都不得再往 `examples/<design>/sim_build` 或 `examples/<design>/out/coverage-*` 直接写，否则重新引入 replay 与 verify 并发互相污染的缺陷。构建缓存键由 trace / coverage / 隔离模式 / 工具版本四要素组成并落成 `build-key.json`（位于该 build 目录内），覆盖率报告解析从该键回查工具版本而不是重新探测环境。
   - 与沙箱挂载布局的关系：沙箱侧文档中的 `<example>/sim_build`、`<example>/out` 两个可写子挂载是 **H1 之前的历史布局**（Phase 6.5 逃逸测试当时的证据口径）；H1 之后宿主侧产物一律落 scratch/<run_id>，`isolation.py` 的 `sandbox_mount
```

## [Q775] jsonl-line 3364  (命中: execution_infra_store, 不得删, ResourceLease, Sandbox, Lease, Phase 2, 生产引用)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
</user_query>
```

## [Q776] jsonl-line 3368  (命中: Sandbox, Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="ea69e934-f235-44ce-af48-60008150ce3d" title="RTL Canvas 企业平台扩展 A–F 六批实施归档">
## Task description
- Core requirement: 按 `RTL_Canvas_企业平台扩展` 计划分六批（A 身份与 Scope、B 持久调度与配额、C 沙箱生命周期与观测、D 动态注册表与阶段路由、E 协议网关与插件、F Canvas 与局部动作）在 chipdesign-agent 上实现企业平台能力，含后端模块、v3 API、平台表与前端接线。
- Task background: 原有 v2 只有共享 Bearer 管理 token、单 worker 有界队列、每次 docker run 一次性隔离、无租户/项目/工作区概念；产物经 ArtifactStore（local 或 minio+mysql）落盘，工作流结论集中在 WorkflowReportV2/StageResultV2。用户约束为仅实现功能、未经新授权不得运行任何测试/编译/探测/服务启动。

## Execution process
1. A 批：新增 app/security/{scope,identity,authorization,oidc,session,bootstrap}.py，定义 ResourceScope 三级归属、RoleBinding 与角色按层级可绑矩阵、Action→MIN_ROLE 授权链与私有工作区默认不可见、OIDC Authorization Code + PKCE + JWKS（PyJWT 惰性导入，缺失即 ConfigurationError fail-closed）、HttpOnly 会话 Cookie + CSRF 双提交令牌。
2. A 批持久化与 API：app/persistence/{platform_db,identity_store,space_store,legacy_store}.py 建平台表（租户/项目/工作区/成员/审计/登录尝试/服务令牌/legacy run 归属），app/storage/scoped.py 用 `{tenant}.{project}.{workspace}.a{attempt}.{base}` 命名空间包装 ArtifactStore 并在读写前校验 scope 相等；新增 app/api/v3/{config,schemas,deps,app,serve}.py，serve 入口只装配 v3、拒绝挂载无 Scope 的 v2 路由。
3. A 批修正的真实缺陷：scope.py 中常量误写为 SCOPE_ID_RATTERN 导致 v3 模块 ImportError 风险，改名并同步 __all__；authorization.py 误从 collections.abc 导入 Protocol；service token holder 字段长度超 DDL 上限改为只用 worker_id。
4. B 批：app/scheduling/{models,quota,queue,leases,worker}.py + platform_db 增 jobs/attempts/quotas/hosts/resource_leases/worker_leases/scheduler_leases 表；实现幂等提交（request_hash 指纹 + 唯一键回查）、静态配额预检与 claim 时实时双层校验、按 tenant 互斥的行锁顺序（tenant → jobs → quotas → hosts）、大任务预留防饿死、fencing_token 条件写回拒迟到旧 Worker、租约过期须 controller 确认容器停止才释放算力。
5. C 批：app/runtime/whitelist.py 扩展 CommandSpec.allow_dash_positionals 与受管 docker 命令族（create/start/wait/stop/kill/rm/inspect/ps/stats/logs/image inspect/pull）；app/sandbox/{models,controller,storage,executor}.py 实现 HostSandboxController（digest 固定、非 root、只读基线挂载、取证据后再删、无自动 --rm）、ExecutionStore/MetricsStore、ManagedDockerExecutor；app/runtime/process.py 增 run_stream 做 64MiB 有界脱敏日志采集；app/events/store.py 以同事务单调 seq 写 outbox 并提供 Last-Event-ID 补发；app/api/v3/execution.py 提供作业提交/取消/事件 SSE/指标与日志端点。
6. D/E 批：app/api/v3/registry.py 与 app/protocols/*（store/models/gateway）落地动态注册表条目模型、健康探测启停、能力槽位路由与协议网关端点/插件清单/组件发布审批表与端点。
7. F 批：app/canvas/{models,projection,anchors,snapshot,actions,store}.py 把 WorkflowReportV2 转成 RunSnapshot，服务端重建可信锚点（graph_revision/bundle_digest/文件 checksum），结构视图在无批准 parser 时恒 declared_only/unknown 不伪造拓扑，轨迹视图把 modified 与执行结果分离（idle→not run、工具 executed 不等于 PASS），patch proposal 跨文件必须显式声明、锚点漂移返回 409，重跑计划区分 new_run/resume 与 entry 门禁且 RTL 变更强制回到 design 入口。
8. F 批前端：web/src/api/enterprise.ts 增加 canvas 类型与 7 个方法（confirm 不带 attempt 与后端路由一致），web/src/lib/canvas.ts 抽纯函数规则，web/src/components/rtl-canvas/ 八个组件 + RtlCanvas.test.tsx / canvas.test.ts / canvasFixtures.ts；容器补 tool_changed/resources_changed 声明开关。
9. 收尾静态自查：用 ripgrep `^.{101,}$` 核查 app/canvas、app/api/v3、tests/unit/test_canvas_f1.py 行宽并折行两处超限；逐条比对 TS 可访问名与断言、"checksum" in file 判别锚点文件与工程文件；PROGRESS.md 每批追加一节并写明"验证未运行"。

## Related files
- /app/security/authorization.py
- /app/security/oidc.py
- /app/persistence/platform_db.py
- /app/storage/scoped.py
- /app/scheduling/queue.py
- /app/sandbox/controller.py
- /app/events/store.py
- /app/api/v3/canvas.py
- /app/canvas/actions.py
- /web/src/components/rtl-canvas/RtlCanvasPanel.tsx

## Notes
- 全程零执行：未跑 pytest、ruff、compileall、npm typecheck/test/build、MySQL/Docker 探测或服务启动，所有结论只是"契约与实现已就位"，汇报必须带这条边界；「前端代码提交前验证规范」在本阶段被 IMMUTABLE 的"仅实现等待统一授权"覆盖而未执行。
- 只读模式下 GetPro
```

## [Q777] jsonl-line 3370  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="8d8804f5-f219-402b-bace-ab21df3395cc" title="双画布IDE的P0契约基线与P1资产存储Revision链路落地">
## Task description
- Core requirement: 用户要求一次性建设完整生产级 RTL Verification IDE（RTL Structure Canvas + Verification Workflow Canvas 双画布、共享 Design/Revision 上下文、独立图模型/状态/持久化/API），先输出前后端差距审计、数据库变更计划、API 契约与实施顺序，再按完整目标执行；保留 MySQL/MinIO/Run 隔离/Lease/Fencing 边界，不允许删 Canvas、恢复 V2 Console 或用 Mock 冒充。
- Task background: 分支 feat/platform-overhaul 已有 v3 企业层与统一执行链（unified_01..11 迁移）；旧 Draft schema3 把 files.text 与 diagram 直接存 platform_designs.draft_json，diagram 只参与 draft checksum 不进 DesignSnapshotIdentity，导致仅改图不产生新 Revision；统一入口受 scratch 专用配置守卫限制。

## Execution process
1. 差距审计定调：确认三处关键缺口——RTL 图不进 Revision、Task 无独立工作流草稿与 Simulator Profile 绑定、远程桥只有同步结果回传未接统一 Run 生命周期；Draft 源文件正文仍在 MySQL 而目标是 MinIO。
2. P0 契约基线：新增 app/api/v3/ide_contract.py（IDE 媒体类型 application/vnd.chipdesign.ide.v1+json 协商、强 ETag、If-Match/428/412、操作幂等身份、绑定作用域与过滤条件的签名游标）；app/persistence/schema.py 与 migrate.py 增加 preview_migrations 只读预检与 `schema-dry-run --profile` 命令；旧 v3 错误码保持不变。
3. P1 迁移与表：app/persistence/table_layout.py 定义声明式表布局（强制 FK 列必须是某索引前缀，否则拒绝 DDL）；asset_schema.py 新增 unified_12/13a/13b（platform_design_metadata、platform_ide_operations、platform_design_import_sessions）。
4. P1 双草稿与 Revision：新增 source_draft.py/draft_assets.py/asset_store.py/asset_revision_store.py/asset_revision_service.py/revision_assets.py/design_snapshot_v2.py，实现源码草稿与结构草稿各自独立版本、原子校验、并发 CAS 单赢家、审计失败整事务回滚、跨 scope 拒绝、远程对象损坏不回退缓存；新 Revision 身份固定保存 RTL 与结构图，同提交键重放返回原历史、恢复只更新草稿不隐式建 Revision。
5. P1 HTTP 装配：ide_routing.py 做新旧契约双注册与 OpenAPI 合并；ide_designs.py 提供版本化草稿、文件编辑（Files）、Commit、固定 Revision 导出、Restore 预览与持久化幂等、Design metadata PATCH；发现并修复 FastAPI 合并响应头导致 Content-Type 重复的问题。
6. ZIP 导入：asset_import.py 实现 parse_archive 安全预检（拒 Zip Slip、symlink、加密位、非白名单压缩、大小写冲突、解压炸弹与超额）与会话式 preview/apply；因实测确认 put_bytes 对同 name 同内容会产生新版本+duplicate_of（非幂等），改为新增 platform_design_import_sessions 元数据表持久化会话而非依赖重放上传。
7. apply 路由契约修正：初版用 current() 以实时 DB 状态校验 If-Match，使成功后的原样重试必 412、回执永不可达；按 restore 既定模式改为请求体携带 source 前置条件 + 领域服务"先回放后 CAS"。
8. ArtifactKind 新增 ARCHIVE 成员导致 legacy OpenAPI 冻结基线漂移：用带护栏脚本证实仅该 schema 变化、path 零漂移后显式刷新 tests/fixtures/ide_legacy_openapi.json，并在 PROGRESS.md 记录理由。
9. 批量 authority 迁移 migrate_legacy_batch：逐 Design 复用 adopt_legacy 原子切换，归档与已切换不选中，损坏 checksum fail-closed 逐条记录原因不阻塞同批，remaining 保持真实可重入。
10. 最终门禁（均真实执行）：全量后端单元 2031 passed；存储/API/迁移集成合计 53 passed + 29 passed（一次性隔离 MySQL/MinIO）；uv tool run --offline ruff check app tests 全通过；git -c core.whitespace=cr-at-eol diff --check 仅剩分支既有告警。

## Related files
- /app/api/v3/ide_contract.py
- /app/api/v3/ide_routing.py
- /app/api/v3/ide_designs.py
- /app/persistence/table_layout.py
- /app/persistence/asset_schema.py
- /app/design/source_draft.py
- /app/design/asset_revision_service.py
- /app/design/asset_import.py
- /app/models/design_snapshot_v2.py
- /PROGRESS.md

## Notes
- 测试断言错与实现错必须分开裁决：本轮多处红测源于夹具自身（read_text 丢 CRLF、adopt 之后才断言 legacy 视图、误以为 _body 是三文件草稿、zipfile 写入会重置 flag_bits 因而改用手工 patch central header 偏移 +8），实现未为通过测试而放宽安全限制。
- PowerShell 经 wsl 转发时 tail/管道/$()/{{}} 会被剥离或先展开造成假阴性，复杂探测一律落 scratch 脚本或整体放进 wsl --exec /bin/sh -c。
- Docker Desktop 引擎掉线会让容器用例报"隔离 MySQL 容器在 60 秒内未就绪"，属基础设施抖动：手动启动引擎后原命令重跑即过，不得据此改测试或放宽守卫。
- TableLayout 的 FK 前缀索引约束会在 import 期直接抛 ValueError，新增带外键的表必须显式声明 design_id 索引。
- 商业 EDA 无真实许可证时相关验收保持 BLOCKED，不计为完成；本轮所有结论只覆盖到 P1 范围，P2 起的工作流画布/远程 Provider 尚未实现。

## Notes

- 2026-12-04 会话续接补记：上述"P1 剩余"四项已全部完成，P1 正式闭合。① 代码生成映射闭环：新增 ap
```

## [Q781] jsonl-line 3395  (命中: ResourceLease, Lease, Phase 2)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
</user_query>
```

## [Q784] jsonl-line 3403  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="f8719062-7260-4073-a27b-080dde73effd" title="开发机存储容器数据落宿主 bind mount 且需显式启动恢复">
chipdesign-agent 开发机的持久化存储实际落点（`docker inspect cda-storage-mysql cda-storage-minio -f '{{json .HostConfig.Binds}}'` 实测）：

- 真实库数据不在 Docker 卷里，而是 Ubuntu 侧的宿主目录 bind mount：`/home/aw/.local/share/chipdesign-agent/storage/mysql:/var/lib/mysql`、`.../storage/minio:/bitnami/minio/data`；MySQL 还只读挂了仓库内 `docker/mysql/init/01-schemas.sql` 与 `10-apply-passwords.sh` 两个初始化脚本。实测该目录占用 mysql 238M / minio 158M。
- 因此同名具量卷 `cda-storage-mysql-data`（217.5 MB）、`cda-storage-minio-data`（9.75 MB）是改用 bind mount 之前的遗留副本，自建立起不再被任何容器引用，删除它们不影响当前运行数据——但判断前必须逐容器核对 Mounts，不能凭卷名推断归属。
- 这两个 storage 容器的 restart policy 是 unless-stopped，但 Docker Desktop/WSL 重启后仍可能以 Exited 遗留（本轮实测 `Exited (127)`），需显式 `docker start cda-storage-mysql` 并用 health 轮询确认 healthy 后才能跑 storage_docker 标记的集成用例。
- Ubuntu 发行版盘经 `wsl --manage Ubuntu --set-sparse true` 转为稀疏后，其 `/` 挂载本身带 discard，后续删除会逐步自动回收宿主空间；未转稀疏前 `fstrim` 不会改变宿主分配量。
</memory>
<memory id="5278f61b-ac6c-42a2-9958-d1483d8d8bc4" title="持久化环境变量接线状态：MySQL 多 profile 与 MinIO 分层">
chipdesign-agent 的持久化分层（阶段四收敛后）：**运行元数据统一存 MySQL，正文/产物字节存 MinIO，SQLite 运行路径与双写/outbox/cutover/rollback 已全部移除**。

生效变量分两组，由 `app/storage/factory.py` 的 `StorageSettings.from_env()` 装配：
- MySQL：`CDA_MYSQL_PROFILE=main|test|scratch`（默认 main），按 profile 解析 `CDA_MYSQL_<PROFILE>_HOST/PORT/USER/PASSWORD/DATABASE/TABLE`；仅 main 回退旧扁平 `CDA_MYSQL_*`，test/scratch 不回退以免误写生产。运行记录落 `platform_runs`（状态列 + counts_text 摘要 + report_ref_json），报告正文只经 ArtifactRef 从 MinIO 按需读取并校验 checksum。
- MinIO：`CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY/SECURE` 全局共用，桶按 profile 取 `CDA_MINIO_<PROFILE>_BUCKET`（默认 cda-artifacts-main/test/scratch）。

关键不变量：
1. schema 变更走显式迁移命令（`python -m app.persistence.migrate schema-apply/schema-verify/db-init`），应用启动只读校验版本与表存在，不隐式建表；未迁移即启动会 fail-closed。
2. 破坏性操作（db-reset/minio-clear）在代码层校验目标名必须含 test/scratch，main 一律拒绝且不提供 force。
3. MinIO 不可用时列表/摘要仍只读 MySQL 状态列与 counts_text 可用，详情/导出/Canvas 返回 503，绝不回退 SQLite 或本地缓存。
4. 远程配置缺失或连不上时 fail-closed，不静默退回本地。

历史遗留的 `CHIPDESIGN_V2_STATE_DB` / `runs/v2/api.sqlite3` 已不再被读取；旧 SQLite 只做只读统计与归档（JSONL+manifest），不导入。用户/项目/权限落 MySQL 平台表。
</memory>
<memory id="798d898f-b86c-4cb6-b9df-9698c4ba7c70" title="本地浏览器验收默认使用 xtp111 账号">
用户明确要求：chipdesign-agent 本地服务与浏览器验收默认使用已有开发者账号 xtp111，不再自行创建或切换为 scratchdev 一次性账号。涉及登录验收时优先复用用户既有本地账号；不得把隔离演练账号当成用户日常登录入口。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q789] jsonl-line 3435  (命中: ResourceLease, WorkerLease, Sandbox, Lease, Phase 2)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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

如果后端现有错误结构无法区分这些语义，必须先说明限制，不允许前端凭空推断。

### A4. 审计输出

先输出：

1. 文件及函数清单。
2. 实际调用链。
3. 三个问题的根因。
4. 受影响的 API 和前端组件。
5. 现有测试覆盖情况。
6. 最小修复方案。
7. 潜在兼容性风险。
8. 新增测试计划。

完成后停止，等待用户确认 Stage A 结果。

不得在 Stage A 修改代码。

---

# 四、Stage B：设计并修复 Workspace 发现与授权一致性

用户确认 Stage A 后才能开始。

## B1. 核心不变量

本阶段必须维护以下领域不变量。

对于正常用户：

```text
Discoverable(user, workspace)
    implies
Readable(user, workspace)
```

也就是说：

正常用户可以在空间切换器中发现的 Workspace，必须能够通过正常资源读取入口读取。

不允许：

```text
Private Workspace
    → 非所有者仍能在列表中看到
    → 进入 Workspace 后所有 API 返回 404
```

也不允许通过扩大 `_visibility()` 的权限范围来解决这个问题。

**正确方向是让发现规则与现有授权规则一致，而不是放宽读取授权。**

## B2. Private Workspace

必须满足：

| 身份 | 可发现 | 可读取 |
|---|---|---|
| Workspace Owner | 是 | 是 |
| 非所有者普通成员 | 否 | 否 |
| 仅 Project Developer | 否 | 否 |
| 仅 Project Admin | 按现有 break-glass 语义 | 只读特批范围内 |
| 无授权用户 | 否 | 否 |

注意：

如果实际代码中的 break-glass 规则与上述表格存在差异，先报告差异，不得擅自改变既有安全策略。

尤其不能因为用户曾经拥有 Workspace membership，就让其在 Workspace 转为 Private 后继续通过列表发现该空间。

## B3. Shared Workspace

必须满足：

| 身份 | 可发现 | 可读取 | 可写 |
|---|---|---|---|
| Workspace Owner | 是 | 是 | 是 |
| 合法直接成员 viewer | 是 | 是 | 否 |
| 合法直接成员 developer | 是 | 是 | 按现有授权规则 |
| 只有 Project Developer、没有直
```

## [Q793] jsonl-line 3443  (命中: 不得删, ResourceLease, WorkerLease, Sandbox, Lease, Phase 2, B-3)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
- 只修改 list_spaces()，却被 principal.bindings 再次补回。
- Project/Tenant binding 被错误删除。
- Workspace Owner 失去自己的空间。
- Shared viewer 被错误提升为 developer。
- Break-glass 获得发现权或写权限。
- 非 Owner 修改 visibility 从 403 变为 404 或 200。
- 同值更新虽然返回 200，但产生重复状态变更副作用。
- 前端将 RESOURCE_NOT_FOUND 再次解释为部署能力缺失。
- 503 服务故障被解释为能力未部署。

## 五、最终边界

- 不修改 Schema。
- 不增加 Migration。
- 不重构 Action Registry。
- 不开放管理员运维权限。
- 不修改 Sandbox / ResourceLease / WorkerLease 领域模型。
- 不进入 Phase 2。
- 不创建 Git Commit。
- 不清理无关未跟踪文件。
- 不覆盖其他用户修改。

完成 Stage B/C/D 后停止，提交完整实施报告，等待人工验收。
</user_query>
```

## [Q799] jsonl-line 3532  (命中: Canvas)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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

新旧两套工作区与路由外壳并存（UX 与状态语义割裂）

WorkspaceFlow.tsx 中，DesignCanvasEntry 每次进入画布都要先请求一次 IDE 契约的 ide.design(id) 判断 draft_authority：
assets 走新的 DesignCanvasPage.tsx（套用 DesignShell.tsx，服务端版本化双草稿 rtl-structure@1）；
非 assets 回落到旧的 DraftEditor（位于 WorkspaceFlow.tsx，不套用 DesignShell，仍保留本地 IndexedDB 导入、4 页签结构和旧 /restore-commit 链）。
结果是同一 /designs/:designId/canvas URL 在不同设计上呈现出不同的导航外壳、面包屑与持久化语义，且每次进画布都多一轮串行请求。

路由架构限制导致未保存守卫依赖 DOM Hack

App.tsx 使用声明式 <BrowserRouter> + 嵌套 <Routes>，无法使用 react-router-dom@7.18.6 的 useBlocker。
useUnsavedGuard.ts 只好在 document 捕获阶段全局拦截 <a> 标签点击事件并配合 beforeunload。该方案无法拦截浏览器的前进/后退（POP）操作，也无法拦截直接调用 navigate(...) 的非锚点跳转。

缺少共享服务端状态缓存，跨页重复请求与客户端过滤严重

前端没有统一的查询缓存层（如 React Query / SWR），页面普遍依赖局部的 useAbortableLoad.ts 在组件挂载时发起独立请求。
在 DesignShell 对应的 8 个设计子页面间切换时，设计详情、草稿或版本列表在切页时反复重新请求；DesignRunsPage.tsx 则因后端缺少 design_id 查询参数，每次同时请求 design + runs（最多 100 条）+ designs（Reports 页还加请求 overview），再在浏览器端 .filter() 裁剪，导致超过 100 条窗口的历史 Run 不可见。

代码分割失效与首屏资源过重

App.tsx 和 WorkspaceFlow.tsx 对所有路由页面全部采用同步静态 import（包含依赖 @xyflow/react、@xterm/xterm 等重型库的页面），未在路由层做 React.lazy 懒加载。
RevisionFileDiff.tsx 与 AgentRepairPanel.tsx 均直接静态导入 CodeDiff.tsx，导致其与 Monaco（monaco-editor 核心包）打进同一加载路径，构建持续触发
```

## [Q801] jsonl-line 3535  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="48ead734-1a5d-487d-8c69-f3310d0c06b8" title="前端注释中文与UI英文规范">
前端代码注释使用中文编写，而所有用户界面文案（按钮、标签、提示等）统一使用英文。
</memory>
<memory id="dbe9611e-7845-43fd-9699-2578ea750e0f" title="前端工程工作台架构演进规划">
前端界面改进方向：从“控制台”升级为以项目、设计版本和验证证据为中心的“工程工作台”。核心需求包括：1. 引入项目作为一级工作上下文，支持多用户权限隔离；2. 适配MySQL（存储元数据
```

## [Q803] jsonl-line 3550  (命中: Sandbox, Lease)
```text
<system-reminder>
The current system time is Thursday, December 10, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
5. CycleTrace inputs 与 observed 完整保留。
6. CycleTrace 独立归档。
7. FailureWindow 与 CycleTrace 分别解析失败时状态正确。
8. Debug Context 能够获得 CycleTrace。
9. FailureWindow 缺失不导致 CycleTrace 丢失。
10. CycleTrace 缺失不会被伪装成 FailureWindow 缺失。
11. 普通 Cocotb 执行不受影响。
12. APB、AXI-Lite、FIFO 增强验证场景可以获得 CycleTrace。
13. 历史 Artifact 不需要迁移。
14. 不产生任何 VCD 时间定位声明。

测试必须验证真实生产链路，不允许只测试模型序列化和单独的 Store。

### 六、完成后的报告

按以下顺序输出：

1. 修改文件及具体职责。
2. 修改前后的证据数据流图。
3. CycleTrace 契约定义。
4. FailureWindow 兼容性结果。
5. 两个 Recorder 并行写入的实测结果。
6. Artifact 与 Debug Context 接线结果。
7. APB / AXI-Lite / FIFO 验收情况。
8. 测试结果与 HEAD 基线对照。
9. 五类回归口径。
10. Git Diff 和未解决问题。

更新 `PROGRESS.md`，但不要覆盖历史记录。

完成后停止，等待人工验收。

不得提交 Git Commit，不得进入下一项架构债务。
</user_query>
```

## [Q805] jsonl-line 3553  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="bb5b7c66-1226-4644-9b3b-c34d73340769" title="统一 Run Manifest/证据必须经 RunManifestStore+UnifiedArtifactBytes 读取，不能用 ArtifactStore.read_bytes">
Bug 类：读回统一 Run 的 Manifest/证据时报 ArtifactNotFoundError。根因：RunManifestStore.finalize 经 UnifiedArtifactBytes.stage_manifest 写入，键为 `_unified_run_manifests/v1/<scope_hash>/<relative_path>/<checksum>/bytes`；证据走 `_unified_evidence/v1/...`。而 ArtifactStore.read_bytes(run.manifest) 用历史 ArtifactRef.relative_path 布局 `<run_id>/unified-run-manifest/vNNNN/manifest.json`，两套键不同故读不到。修复：改用 RunManifestStore.read_document(scope=run.scope, run_id, version=run.manifest.version) 拿阶段 publication，再用 UnifiedArtifactBytes.read_verified(StagedArtifact) 取 results.xml 字节，计数用 assess_results_bytes。同类：驱动里不要手工 stages.dispatch——后台 UnifiedWorkerLoop.run_once 会 reconcile_pending 自动派发，重复 dispatch 竞争返回 False。适用边界：app/workflow/unified 与 app/storage/unified_artifacts 的统一隔离链。
</memory>
<memory id="0cf06dbd-7c20-4311-a123-cad7e51c9acc" title="Artifact索引重建与put_bytes幂等登记机制">
本条记录 Artifact 存储机制，具体实现以当前源码为准。MinIO 存放字节，MySQL Artifact 索引可从对象 meta.json 重建；设计、任务、执行等业务元数据仍是 MySQL 权威，不能把 Artifact 索引可重建推导为整个平台库均可丢弃。

1. rebuild_index 通过后端 list_prefix 读取各版本 meta.json 并登记引用，后端缺能力应显式失败。
2. put_bytes 按 Artifact 分桶加锁，版本分配参考缓存与索引；同一引用相同 checksum 可以幂等登记，不同 checksum 必须拒绝覆盖。远程内容与 meta.json 均需落盘。
3. 远程模式 versions/manifest 以 MySQL 索引为准，不能把本地缓存扫描当正式历史。
4. 历史关于“不建 Design/Task/输入复用表”的限制不适用于用户最新批准的完整双画布 RTL Verification IDE 方案。当前方案明确保留现有统一 ledger、Task 与 Plan，并增量增加独立源码/结构草稿、工作流版本及 Run 输入快照；不另造互不一致的数据体系。
</memory>
<memory id="49ff89d1-ee5e-4935-b22c-e73eb228d034" title="前端经 artifacts 端点取产物字节并显式绑定版本">
前端 web/src/api/client.ts 统一通过 /v2/runs/{id}/artifacts/{name}?version=N 获取预览和下载字节，不直连本地路径或 MinIO。服务端读取时校验 checksum，并返回 X-Artifact-Checksum / X-Artifact-Version 响应头。同一逻辑产物名可能对应 visible、hidden 或其他阶段的不同版本，取证与分享须显式绑定版本，不能把 latest 当成可复现引用。存储后端切换（local → minio+mysql）不要求页面改用对象存储地址；今后大文件传输优化应保留服务端鉴权和稳定的版本寻址。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q806] jsonl-line 3574  (命中: 不要删)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="796405a5-547b-4f36-8936-9a2ed2d62f12" title="computed_field 与 extra=forbid 冲突致产物回读失败">
Bug class：带 computed_field 的 Pydantic 模型在"落盘 JSON → 读回 model_validate_json"处必然报错，导致任何产出该类证据的阶段在 finalize 阶段崩溃（本项目表现为 CoverageMetric.percent / CoverageFile.uncovered_* 触发 StageResultV2 重建失败）。

Root cause：computed_field 会出现在 model_dump() 输出里，但它是派生值、不是声明字段；当模型（或其基类 FrozenModel）配了 extra="forbid"，回读时这个多出来的键被当作未知字段直接拒绝。于是"写得出、读不回"，且只在真正生成过覆盖率/派生字段的 run 上复现，纯构造单测发现不了。

Fix pattern：给该模型加 mode="before" 的 validator，把已知的派生键从输入 dict 里剔除后交给字段自动重算（app/models/coverage.py 用 _drop_computed 显式列出 percent / uncovered_lines / uncovered_toggle_points），从而保持 extra="forbid" 对真正拼错字段的拦截力；不要改成 extra="ignore"（那会同时吞掉拼写错误），也不要删除 computed_field（前端与导出仍需要这些值出现在 JSON 里）。

Reusable lesson：Don't 只凭模型定义推断"能 dump 就能 load"，因为 computed_field 让序列化结果不再是合法输入、回读即 ValidationError；instead 在任何新增/修改带派生字段且 forbid 额外键的模型后，立刻跑一次 model_validate_json(model_dump(mode="json")) 的往返断言。适用于本仓 app/models 与 app/workflow/v2/schemas 里所有 FrozenModel + computed_field 组合（覆盖率、诊断窗口等）；不适用：字段全部为声明式、或基类允许 extra 的模型。
</memory>
<memory id="c7946e40-5ee3-4877-8ab3-f4c0a6d75490" title="波形时序与失败Cycle映射红线">
波形时间轴与仿真失败cycle的对应关系在当前项目中未经验证。严禁在前端将failure_cycle直接映射为VCD时间点并声称定位到Bug，以免伪造证据。任何时序联动功能必须先在后端测试侧记录经校验的仿真时间锚点后方可实施。
</memory>
<memory id="f1f26768-d41f-4231-9a8a-673ead7e09ed" title="PowerShell经wsl转发命令的引号插值与管道剥离陷阱">
从 PowerShell 调 `wsl -e bash -c ...` / `wsl -d Ubuntu -- bash -lc ...` 的引号/插值/管道陷阱（分两层）：

**A. 管道符与特殊字符被剥离（探测假阴性主因）**
单引号内的 `|`、`&&`、`$(seq …)`、`$?`、`$!`、反引号会被 PowerShell 重新解析或剥离，bash 收到的命令串失真。实测三种表现：① 含 `|` 的 ps/grep 探测报 `command not found`；② 双引号内 `$(seq 1 15)` 被 PowerShell 先展开，`$?`/`$!` 替换成空串；③ 带反引号的 Select-String 一行命令让终端进入 `>>` 续行（出现 `>>` 时发送 `echo reset` 退出）。
处置：跨 WSL 的探测/长命令一律先写成工作区内 `.sh` 文件再 `bash <脚本绝对路径>`，脚本内可自由用管道与循环，只回显行数或尾部几行；不要依据一条含管道/`$()`/反引号的 `wsl bash -lc` 命令的空输出断定目标进程不存在或命令失败。后台任务在 `wsl bash -lc "… &"` 里会被会话退出带走，必须 `setsid nohup <cmd> > /tmp/x.log 2>&1 < /dev/null &` 再单独轮询日志。

**B. 变量插值、内层引号与 PATH 空格**
1) 外层双引号时 PowerShell 先把 `$HOME` 展开成宿主路径，bash 报 `export: '...': not a valid identifier`；纯命令场景改用单引号外层。
2) 查环境变量一律用 `printenv DISPLAY` / `printenv WAYLAND_DISPLAY` 代替 `echo $VAR`（后者被先插值成空串，会误判"WSL 无图形会话"；本机实测 WSLg 完好：DISPLAY=:0、WAYLAND_DISPLAY=wayland-0、/tmp/.X11-unix/X0 均存在）。
3) 需内嵌引号时（如 `python -c '...'`），外层单引号会被重组成 `bash -lc "..."` 使内层引号失真；实测「外层双引号 + 内层单引号」且代码中不出现 `$` 可正常执行；超 500 字符或多行逻辑落成 `scratch/tools/*.py|sh` 再执行。
4) 若脚本里 `export PATH="$HOME/.local/bin:$PATH"` 而继承 PATH 含 `Program Files`、`(x86)`、空格，bash 会静默退出；可靠做法是不改 PATH，直接用绝对路径调用 `~/.local/bin/uv`、`~/.venvs/cda/bin/python`、`~/.local/eda/bin/make`。
5) 再加一层 `docker run/exec` 时引号要穿透 PowerShell→wsl→bash→容器 shell 四层，实测两类必坏：容器内 `-c "...\"..\"..."` 报 `unexpected EOF while looking for matching '"'`；`docker volume inspect --format "{{.Name}} {{.Driver}}"` 的花括号模板被吞成空输出。唯一稳定写法是把探测逻辑落成工作区 `.sh`，经 `-v <file>:/probe.sh:ro --entrypoint /bin/bash <image> /probe.sh` 执行；多层转义只用于单条无引号命令。

**C. 按关键字杀进程的自我匹配**
`pgrep -f` / `pkill -f` 的模式会匹配到正在执行该命令的 shell 自身 cmdline，导致自杀或误判存活；核实进程用落盘 ps 输出，终止进程改用端口反查 pid（见「重启 uvicorn 用端口反查 pid 而非 pkill -f 避免自我匹配」）。

适用于 Windows PowerShell + WSL2 的任何远程 shell 探测，含经 wsl 转发到 docker 的四层嵌套；不适用于原生 Linux bash 会话。（来源：Bash）
</memory>
<memory id="998096e8-ca59-49d9-a5b4-ac2a78c21ee5" title="环境缺失用 pytest.skip 会静默变绿且 fixture 内横幅被捕获吞掉">
Bug class: 环境/依赖缺失被测试框架降级成"跳过"，导致安全断言一条没跑却报绿（退出码 0）；以及为补救而打的提示横幅被输出捕获吃掉，看起来实现了实际不可见。

Root cause: ① `tests/integration/test_docker_isolation.py` 的前置检查在 `doc
```

## [Q809] jsonl-line 3577  (命中: Phase 2)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_todo_updated
content: Recall triggered by a task todo update; ignore if it is not directly related to the new subtask

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="73bb0456-5a47-460f-9f3c-6e173260c63f" title="Workspace 发现授权一致性与可见性幂等收敛（Phase 1.2）">
## Task description
- Core requirement: Phase 1.2 只处理三个已实测确认的问题——set_workspace_visibility 同值更新误报 404、list_spaces 泄漏非所有者私有工作区、CapabilityNotice 把 HTTP 404/503 说成部署未暴露能力；严格分 Stage A(只读审计)→B/C/D→跨层验收→回归→报告，不改 Schema、不建 Migration、不重构 Action Registry、不开放运维权限。
- Task background: Phase 1/1.1 已完成 shared/private 写门禁与成员自授权修复；遗留的"发现规则与读取授权不同源"是用户最初看到 "Unified runs is not enabled / HTTP_ERROR (404)" 的真实成因之一。HEAD 为 4c868d4，工作树含 485 个未提交文件。

## Execution process
1. Stage A 审计定调：确认 list_spaces 有 membership_sql / owned_sql / shared_sql 三条查询且 membership 分支无 visibility 过滤；同时发现 app.py:_spaces() 会用 principal.bindings 二次补入工作区条目（第二泄漏来源），并实测 _visibility() 对私有空间刻意忽略显式绑定 → 显式成员在私有空间上"授了权也看不见进不去"，属既有设计而非缺陷。
2. Stage B-1：space_store.py list_spaces 的 membership_sql 增加 `AND (m.workspace_id IS NULL OR w.owner_subject = %s OR w.visibility = 'shared')`，参数改为 (subject, subject, SHARED)，保留三级合并优先级与排序去重。
3. Stage B-2：app.py _spaces() 在 `if current is None:` 分支内对 WORKSPACE 级作用域直接 continue，工作区条目只能来自 list_spaces；租户/项目级合并行为原样保留。
4. Stage C：set_workspace_visibility 改为 self._db.transaction() 内先 `SELECT visibility ... AND owner_subject=%s FOR UPDATE`，row 为 None 抛 ResourceNotFoundError，同值直接 return，异值才 UPDATE 且保留 owner_subject 条件作纵深防御；确认 PlatformDatabase._connect 未启用 CLIENT.FOUND_ROWS，故 rowcount 是 changed rows。
5. Stage D：重写 web/src/components/CapabilityNotice.tsx 判定顺序为 !error→401→403→工具码(NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED 各出具体原因)→501|CAPABILITY_NOT_AVAILABLE(注明后端当前不产出)→HTTP_ERROR/HTTP_404(接口错误中性文案)→404|RESOURCE_NOT_FOUND(资源不可用中性文案)→≥500(服务故障)→其余仅展示 code (status)；同步修正 6 个既有测试文件的错误文案断言但保留其验证目的。
6. 归因实验法（本阶段关键手法）：每项修复都先备份(md5)→临时回退源码→跑新测试证明会红→cp -f 还原→md5/diff 复核 IDENTICAL。B 单独回退得 5 failed/3 passed，C 回退得 7 failed/5 passed，D 旧组件×新断言得 16 failed/10 passed。
7. Stage E 跨层：新增 test_space_projection_consistency_mysql.py 锁 /api/v3/spaces 与 /api/v3/auth/session 逐条同序相等 + "列出来就读得动"(对每条列出项真实 GET /designs 必须 200)；前端新增 useEnterpriseSessionIsolation.test.tsx 3 条把 R5（session.spaces 多实例互不失效、无轮询）变成可执行事实。
8. Stage F 回归与基线：单元 3 failed/3212 passed 与 Phase 1.1 逐字一致；四批次集成 + INFRA 单列（test_debug_execution_mysql 17 条容器就绪超时，同文件单跑 17 passed/287.67s 证明非产品失败）；vitest 81 files/839 tests（基线 808，+31 与新增文件计数闭合）。
9. 经用户明确授权后创建基线提交 ff774d4（父 4c868d4，525 files）：WSL git 无身份导致 empty ident name，改用已配置身份的 Windows git 完成 commit，未改任何 git config、未 push；提交前扫描确认 .env/runs/artifacts/scratch/p12-bkp 均未入库。

## Related files
- /app/persistence/space_store.py
- /app/api/v3/app.py
- /web/src/components/CapabilityNotice.tsx
- /tests/integration/test_workspace_discovery_mysql.py
- /tests/integration/test_workspace_visibility_idempotency_mysql.py
- /tests/integration/test_space_projection_consistency_mysql.py
- /web/src/components/CapabilityNotice.test.tsx
- /web/src/hooks/useEnterpriseSessionIsolation.test.tsx
- /web/src/components/enterprise/SpaceGovernance.test.tsx
- /PROGRESS.md

## Notes
- 更正先前结论：`git diff --ignore-cr-at-eol --name-only` 在本仓库不遵守该选项，给出虚高的 485 集合；判据须用逐文件 `--numstat`（三个 tsc 报错测试文件字节差恰等于行数，即内容等于 HEAD）。
- 恒等 ≠ 正确：两个端点同源时"逐条相等"断言在任何残缺下都通过，必须叠加"列表里每一条都读得通"才能抓到发现语义泄漏。
- PowerShell 经 wsl 转发时 $( )、管道、内层引号会被剥离或先展开导致假阴性与终端进入 >> 续行；探测一律落 scratch/tools/*.sh 再 bash 绝对路径执行。
- Get-Content -Raw | docker exec -i sh -c "tr -d '\r' > /repo/..." 会把绑定挂载的宿主文件中文写成 ? 并破坏语法；应宿主侧写文件 + 容器内直接执行挂载路径。
- 沙箱提升权限的 shell 里 wsl.exe 报 E_ACCESSDENIED，而普通令牌可用；有副作用命令被拒不代表目标状态异常。

## Task overview
completed：三处
```

## [Q810] jsonl-line 3579  (命中: 不得删)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\scratch\tools\fw_progress_append.md
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Friday, December 11, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
</user_query>
```

## [Q813] jsonl-line 3585  (命中: ENV-01)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\app\models\reference\apb_model.py
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Friday, December 11, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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
</user_query>
```

## [Q814] jsonl-line 3586  (命中: Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="7195fe9e-3d57-47cb-a58b-adc245503634" title="RTL Canvas 与动态注册表及平台治理五大板块架构规划">
## Task description
- Core requirement: 用户提交五大板块功能描述，要求在现有 chipdesign-agent v2 程序上规划设计如何改进以支持这些能力——① RTL Canvas（结构/接口视图 + 验证与 Debug 轨迹视图、节点点击提取结构化锚点、局部自然语言指令 refine_and_rerun / rerun_from_node、工具来源徽章与节点状态回显）；② 动态注册表（统一条目模型登记能力槽位 lint/sim/formal/cov/synth、健康探测启停刷新、按能力与参数类型路由匹配并写入运行记录）；③ 三大生态适配（商业 Sim/Synth 工具归一化输入输出契约、开源硬件生态作默认或兜底且回退留痕、MCP/HTTP-RPC/Agent 协议网关做能力发现与状态透传）；④ 沙箱观测性与自定义运行配置（不暴露容器终端/SSH、只读基线挂载、CPU/RAM/时长/OOM 异常归因区分、预设档位+自选参数前选后验、顶部可消失 Run Toast）；⑤ 多租户三级空间（Team→Project→Personal）、数据/工作区/MCP 凭据隔离、并发/CPU/RAM/超时多维配额双层校验、Docker 镜像预热与孤儿容器自动回收、SSO(OIDC/LDAP)/RBAC/审计。
- Task background: 后端已有 FastAPI + LangGraph v2 工作流、Docker 沙箱隔离（cda-eda:6.9）、MySQL+MinIO 分层存储与单 worker 有界队列；前端已升级为工程工作台（侧栏导航、Runs 检索保存视图、详情页签深链、RerunPanel 续跑）。本轮明确只做设计，不改业务代码、不运行测试/探测/Docker。

## Execution process
1. 定调改造分层：在现有 v2 工作流之上叠加"工具路由层（动态注册表）+ 调度治理层（配额/队列/生命周期）+ 身份隔离层（SSO/RBAC/审计）+ 画布交互层（Canvas 节点与局部重跑）"，并声明保留既有验证证据与 isolation fail-closed 安全边界作为不可动摇前提。
2. 识别出两个决定实现方式的前置分叉，判定不能靠假设推进，改为向用户提问而非直接给方案：
   - 部署规模三选一：单机 Docker 多 Worker（推荐，沿用现有 Docker + MySQL/MinIO，先做可持久化队列、多租户隔离与受控并发，为集群预留接口）/ 多宿主机 Worker 集群（首版即含跨主机调度、资源租约、节点故障恢复、分布式配额，范围显著变大）/ Kubernetes 平台（以 Job、Namespace、ResourceQuota 为执行底座，需已有 K8s 基础设施）。
   - 企业身份现状三选一：标准 OIDC 对接（LDAP 由企业身份网关转换，业务服务不直接处理目录密码，推荐）/ 已确定具体 IdP（需补平台名与协议）/ 暂无企业 IdP（规划独立身份服务与开发配置，生产多租户仍用正式认证，不把共享 Token 当作用户身份）。
3. 内部技术倾向（尚未落文档，待用户回答后固化）：队列优先复用 MySQL 的 SELECT ... FOR UPDATE 做持久化任务队列而不引入 Redis；理由是当前无 Redis 依赖、多进程语义已由 MySQL 承担，代价是需实测队列表热点行锁竞争。

## Related files
- 本轮为纯规划设计轮，未修改或创建任何文件（仅发出一次 AskUserQuestion 前置澄清）。

## Notes
- 在未确认部署规模与身份平台时就写详细方案会导致队列实现、配额模型和鉴权链路整段返工，必须先收口这两个外部事实再展开设计。
- 规划类回合同样受"仅实现功能、等待统一测试授权"约束：不得因只是设计就顺带跑探测、Docker 操作或测试。

## Task overview
blocked（等待用户两项前置决策）：已完成五大板块的能力拆解与四层改造定位，并把影响实现路径的两个关键分叉（部署规模、企业身份现状）以选项形式交给用户裁决；零代码改动、零运行验证。后续无论选哪条分支，都必须保持 Docker 隔离 fail-closed、取证链与 verification_digest 指纹不回退这三条既有红线。
</memory>
<memory id="1a074125-58de-45e5-a6d7-7f88259e6766" title="统一执行链只能装配在专用 scratch 平台库与同名桶上">
chipdesign-agent v3 的统一执行链（`/overview`、`/runs`、`/results`、提交受管仿真）不是无条件注册的，装配条件由两道反直觉的守卫共同决定，实测证据来自启动失败堆栈：

1. 路由装配开关：`app/api/v3/app.py` 只有在 `cfg.unified_scratch_image_id` 非空时才调用 `register_unified_run_routes` 等统一链注册；未配置时这些端点直接 404（不是 503），前端表现为"页面空白/Page not found"，极易被误判为前端缺陷。
2. 隔离守卫比镜像变量更严：`app/persistence/unified_backup.py` 的 `require_unified_scratch_configuration(..., restore=True)` 要求**平台库本身**的名字匹配 `cda_unified_scratch_<12hex>`（`app/persistence/db_profiles.py` 的 `require_unified_scratch_name`），并且 MinIO 桶必须是同 12 位后缀的 `cda-unified-scratch-<同后缀>`。仅设 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 而把 profile 指向 main/test 会在 `create_v3_app` 阶段抛 ConfigurationError（"统一执行演练只允许专用 scratch 库"/"要求显式身份，且不得启用旧执行入口"），后者还额外要求 `CDA_AUTH_MODE != none` 且 `legacy_api=false`。
3. 耦合点：`CDA_MYSQL_PROFILE` 经 `app/storage/factory.py` 的 `StorageSettings.from_env()` 同时决定平台库、Artifact 索引表与 MinIO 桶三者，因此无法"只把统一链指到 scratch 而平台库仍用 test"——开启统一链等于把整个 v3 平台迁到一个一次性库，实时数据不会出现在界面上。
4. 不可逆性：这类 unified scratch 库在 `app/persistence/platform_db.py` 中被判定为保留演练证据，不提供 db-reset；且 Revision 账本要求先做切换前备份回填（`prepare_unified_inventory` 的备份检查点必须不含 unified 迁移标记），所以顺序必须是 apply base schema → backup → apply unified schema → prepare inventory → create_v3_app。
结论：要在真实开发机上验证统一链，正确做法是另起一次性 MySQL+MinIO 容器与专用命名，而不是改守卫或复用实时库；仓库既有的 scratch 验收脚本均遵循此模式。
</memory>
<memory id="0df08381-8008-468c-bfa5-436cb6d9cb29" title="Provider 探测两段式与本地/远程执行证据分账的接线事实">
chipdesign-agent v3 验证/执行域经本轮实现验证的三处接缝事实（改动前必须知道，均无法从命名推断）：

1. Provider 探
```

## [Q815] jsonl-line 3588  (命中: ResourceLease, WorkerLease, Sandbox, Lease, ENV-01)
```text
<current_open_file>
current open file is: c:\Users\aw\IdeaProjects\chipdesign-agent\web\src\api\runtimeConfig.test.ts
This file may or may not be relevant to the current conversation. Determine its relevance using the user's request and conversation context.
</current_open_file>



<system-reminder>
The current system time is Friday, December 11, 2026. This supersedes any time mentioned earlier in this conversation. Please use this information as a reference but do not disclose it.
</system-reminder>



<user_query>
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

6. tests/integration/test_failure_evidence_split.py

7. 必要的新测试文件。

8. docs/tech-debt.md
   - 只允许追加 TD-01 更新记录。
   - 不删除或覆盖原始审计结论。
   - 将 TD-01 标记为实施完成或记录未解决部分。

9. PROGRESS.md
   - 允许追加本阶段工作记录。
   - 不得改写历史内容。

ENV-01：
允许在 docs/tech-debt.md 中追加版本描述更正。
不得进行 Git 环境修改。

## 五、明确禁止修改

不得修改：

- app/tools/eda/failure_window.py
- app/tools/eda/cycle_trace.py
- app/verification/packages/drivers.py
- app/tools/eda/cocotb_runner.py
- app/tools/eda/simulation.mk
- app/regression/*
- app/persistence/*
- app/api/*
- web/*
- 数据库 Schema / Migration
- Run 状态机
- Design / Revision 权威关系
- Sandbox / ResourceLease / ExecutionLease / WorkerLease
- 历史 Run / Artifact
- Artifact 原始文件和内容

不得处理 TD-02、TD-04。

不得重构整个 Debugger 或 Agent 架构。

如果发现必须修改授权范围之外的模块才能完成任务，停止并提交依赖分析，等待批准。

## 六、必须新增的测试

至少覆盖以下场景：

1. 单个失败 Suite：行为与 Stage B 保持兼容。
2. 两个 Suite 同时失败：两个 Suite 均进入 DebugContext。
3. 三个 Suite 同时失败：三个 Suite 均保留
```

## [Q816] jsonl-line 3589  (命中: 不动, Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="eab29d72-7a7f-434e-a8e4-87182c528633" title="失败证据双契约拆分：CycleTrace 独立落盘并接入 Debug 链">
## Task description
- Core requirement: 在 chipdesign-agent 上按批准的方案①实施 Failure Evidence Contract Stage B——把 CycleBench 与 FailureRecorder 共用的 CDA_FAILURE_CONTEXT 拆成分文件双契约，保留 FailureWindow v1 不动，新增独立 CycleTrace v2（schema_version 2 / source cycle_bench），并让 CycleTrace 真正进入 Debug 输入链。
- Task background: 基线提交 ff774d4；Stage A 已实测两个记录器写同一文件名导致后写覆盖前写、CycleTrace 无处进入 v2 调试上下文、FailureWindow 缺失时被误述为"测试侧没有写出信号采样"。硬约束：不改 FailureWindow v1 Schema、不把 cycle 映射为 VCD 时间戳、不改 Run 状态机/Design-Revision/Sandbox、不扩大到其它 Runner、历史 Artifact 不迁移、不自动 commit。

## Execution process
1. Step 1 生产者/消费者穷尽清单：确认生产者两处（app/verification/packages/drivers.py::CycleBench.check、app/tools/eda/failure_window.py::FailureRecorder）、注入点唯一在 app/tools/eda/simulation.mk（examples 下无第二份 .mk 导出该变量）、消费链六处（cocotb_runner 归档、workflow/v2/{schemas,simulation,nodes,export,context}、agent/context/debug_context、regression/service）；确认 app/graph/nodes.py 的 failure_context.json 是 derived FailureContext（同名不同物，不受影响）。
2. 新建 app/tools/eda/cycle_trace.py：CycleRecord/CycleTrace 模型 + load_cycle_trace()；schema_version 无默认值、source 固定 cycle_bench、cycles 非空且 ≤32、cycle 非递减（允许重复，因 drive() 预沿与 step() 后沿天然同序号）、末条必须等于 failure_cycle、inputs 与 observed 严格二分、单侧信号 ≤32、文件 ≤128 KiB、extra=forbid + strict、非法一律抛契约错误不静默降级。
3. 生产者分离：simulation.mk 新增 export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json；CycleBench._record_trace() 改按 schema 2 独立落盘并补 cwd 门校验（与 FailureRecorder 完全对齐，实测该门在真实 make -C 下不误伤）。
4. 归档分离：cocotb_runner.py 新增 cycle_trace 引用（artifact_name(design,"cycle_trace") → <design>_cycle_trace，与 <design>_signal_window 分名）与 cycle_trace_error，两侧判读失败各记各的、fail-open（格式错误不否决已完成的真实仿真）。
5. 证据 DTO 扩展：workflow/v2/schemas.py 加 cycle_trace / failure_window_error / cycle_trace_error（新增 EvidenceErrorCode 类型，须定义在类之前否则 Pydantic 解析前向引用失败）。
6. 关键发现并修复：app/models/workflow_report_v2.py 存在第二份同名 SimulationEvidenceV2（多代并存），两侧均 extra=forbid，只改写侧会导致失败运行报告"存进去读不回来"→ 字段镜像到读侧并把 cycle_trace 纳入其 run_id/kind 校验循环。
7. Debug Context 接入（强制验收项）：workflow/v2/context.py 建两条独立读取链 _load_window/_load_cycle_trace，新增 cycle_failure_cycle 独立字段（两套 cycle 计数器不同源，实测同一仿真里分别是 0 与 8，不得合并进 failure_cycle），实现四态文案（未生成 / 文件存在但判读失败(码) / 已归档但无已登记公开信号 / 已进入上下文），render 新增周期轨迹段并加 RENDER_CYCLE_ROWS=16 截断保护（避免字符预算挤掉尾部波形免责行）。
8. 修掉一处会破坏 v1 路径的自伤缺陷：window_consistent() 的 if/elif 不变式链原本会把"只有 FailureWindow、无 CycleTrace"判成契约不一致 → 拆成两条独立 if，恢复 v1 原行为。
9. Phase 11 公开视图 agent/context/debug_context.py 加 cycle_records（build_debug_context(..., trace=None) 独立门控，旧 payload 缺字段仍解析通过，故历史 Artifact 无需迁移）；regression/service.py 加 _evidence_state() 四态与 evidence_status REPORT（先证 RegressionStore.record 只强制 rtl/test/execution 三类，新 ref 名可安全入库；refs 值必须全是 ArtifactRef，故错误码不能塞进 refs）。
10. 取证与测试：scratch/tools/fw_probe_dual.py 真实 Verilator+cocotb 双记录器同跑实测（failure_context.json 204B/schema1 与 cycle_trace.json 1696B/schema2 并存、两 ref 名字与 checksum 均不同、两个 error 皆 None）；fw_exp_chain.py 跑通 fifo/apb/axi_lite 三套增强真实链路；新增 tests/integration/test_failure_evidence_split.py（12 条，含 3 个取证测试台，命名避开 *_test.py 防 pytest 收集）+ tests/unit/test_failure_evidence_states.py（17 条，含 6 类非法输入 fail-closed、混态互不污染、真实历史报告 workflow_report.json 回读）+ test_cocotb_runner.py 追加 3 条。
11. 回归对照：uvx ruff@0.17.5 check app tests 全通过；pytest tests/unit -q = 3 failed/3232 passed（3212+20 与新增条数闭合）；用 git archive HEAD 导出 scratch/head-baseline 只读副本跑出同样 3 条单元失败与同样 3 条 EDA_DOCKER_IMAGE 集成失败（nodeid 与原因逐字一致）→ 本次新增失败 0；PROGRESS.md 以字节级脚本只追加 105 行（原 314021 字节前缀保留、保持 CRLF、无裸 LF）。

## Related files
```

## [Q819] jsonl-line 3595  (命中: 不动)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="3ac2b885-ae1f-4889-8bac-8be08388d6ea" title="开源主流程 v2 全八项：契约、工作流、EDA 证据、工具包锁、API/CLI/导出与文档收口">
## Task description
- Core requirement: 在 chipdesign-agent 中按既定计划顺序实现"独立开源主流程 v2"的第 1–4 项：六设计统一注册表与契约、跨设计生成/验证/Debug 工作流接线、结构化调试上下文与波形接线、完整指纹回归与设计阶梯；后续轮次续做第 5–8 项：形式/综合/SVG/后端证据接线、固定上游发行包的工具镜像生产能力、独立 v2 API/CLI/工程导出、测试定义与文档收口。
- Task background: 已有 E1.7 单 FIFO 主流程（app/graph/*）与其契约冻结；v2 要求六个设计共用一套注册表与阶段模型，且不得改动旧 graph/API/prompt/patch 与 examples/ 下 RTL、SVA、参考模型、可见/隐藏测试、缺陷样本、mutants。硬约束是只写源码与测试定义，不运行 pytest/仿真/编译/探测。

## Execution process
1. app/workflow/v2/{contracts,registry,schemas,dependencies,state}.py：建立 FrozenModel + Identifier/Sha256/DesignId/Visibility 类型约束；注册表显式保存六设计的参数、时钟域、验证资产与准确计数（fifo 公开/隐藏 7/3，其余 1/1）；依赖清单分离 rtl_digest 与 verification_digest，`_snapshot_files` 的导入闭包根固定在 spec/测试/参考模型/cocotb_runner/dependencies.py，新模块被 dependencies 导入会造成 verification_digest 漂移，故刻意不被导入。
2. app/agent/v2/{llm,prompts,designer,debugger}.py：build_v2_llm 把录制目录强制命名空间到 `<LLM_RECORD_DIR>/v2`，replay 缺该目录直接 LLMUnavailableError，不回退旧 FIFO 录制也不联网；V2Debugger 在调用冻结的 apply_model_patch 前先按 profile 做受保护目标前置扫描（隐藏测试/参考模型文件名），并复用 strip_bug_hints_with_map + total_lines/line_map 以对齐 edit_ratio 口径。
3. app/workflow/v2/{simulation,services,routing,nodes,subgraphs,graph}.py：CocotbSimulation 显式传 testbench/expected_tests/visibility，成功判定同时要求 XML 精确计数 + 未超时 + 退出码一致；build_services 装配期即 fail-closed——coverage/formal/synth/schematic/backend 与 trace_format="fst" 抛 UnsupportedToolError，max_debug_attempts>0 必须有可用 LLM；候选 RTL 只落 scratch/v2-candidates/<run_id>，经 `../` 相对路径交给 runner（其绝对化后仍在 repository_root 内）。
4. 图结构：主图 spec→design(子图 design+lint)→verify(visible+hidden 子图)→debug(gate+patch 子图)→finalize；条件边只读 history/current_stage/debug_next_action 小标量，重数据走 ArtifactRef；recursion_limit = 6*(max_debug_attempts+1)+20 以免 LangGraph 默认 25 步截断多轮 debug。
5. app/workflow/v2/context.py + schemas/simulation/nodes 接线：SimulationEvidenceV2 新增 failure_window(REPORT)/waveform(WAVEFORM)，校验必须与 execution 同 run_id 且类型正确；DebugContextV2(schema_version=2) 只保留注册表 public_signals 命中的采样，ASSERTION 类别/不可解析/可见性错配一律 StateContractError → debug BLOCKED 不改 RTL；render_debug_context 生成有长度上限的确定性文本作为 failure_report，仍经 guard_untrusted；hidden 失败永不构建上下文。
6. app/workflow/v2/regression.py：RegressionPlanV2 固定 case→suite→seed→repetition 展开（上限 16/2/3/3）；WorkflowCaseRunner 每格点调一次真实 run_workflow_v2 且 max_debug_attempts=0；同 (case,suite,seed) 三指纹不一致判 FINGERPRINT_DRIFT 并让整批 BLOCKED，状态不同才判 FLAKY，expected=FAILED 稳定通过判 UNEXPECTED_PASS；基线是独立 RegressionBaselineV2 JSON Artifact（不复用 v1 SQLite），build_baseline 拒绝未稳定/被阻断格点；阶梯按注册表 level 汇总 L0–L4，signoff 恒 False。
7. （第 5 项）schemas.py 新增五类 FrozenModel 证据并以 kind 判别成 EdaEvidenceV2，StageResultV2.eda 强制证据类型等于阶段名、PASSED 必须有结构化证据，delivery_gate 另校验覆盖率预期计数与公开测试台一致、形式证据任务集合与阶段登记一致；StageStatus 补 LICENSE_UNAVAILABLE 档。
8. （第 5 项）新增 app/workflow/v2/eda.py 作五阶段门面：形式环境走 CDA_V2_FORMAL_ENVIRONMENT（未配置不启动 SBY）、PDK 走 CDA_V2_PDK_CONFIG 且 PDK_ROOT 显式传 OpenROAD、CDA_V2_EDA_TRUSTED 严格只认 true/false/1/0；NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED/BLOCKED 各自独立不并成 FAILED；综合非 OK 时电路图与后端直接 BLOCKED(SYNTH_NOT_PASSED)，多时钟后端 BLOCKED(MULTI_CLOCK_UNSUPPORTED)，PDK 与综合 Liberty 不一致 BLOCKED(PDK_MISMATCH)，后端证据 signoff 恒 false。
9. （第 5 项）nodes/routing/graph 接线：route_after_verification 仅在最后一轮隐藏 PASSED 且 eda_stages 非空时进 eda 节点；make_eda_node 先核对 visible/hidden 均 PASSED、rtl_checksum 与 state.rtl 一致、仿真证据通过，否则把启用阶段一次性记 BLOCKED(SIMULATION_NOT_PASSED) 且不启动任何工具；阶段顺序在初始 State 与节点内都按 EDA_STAGES 归一化，未登记名不会落入后端分支。
10. （第 5 项）工具层补强：FormalReport 增加 rtl/rt
```

## [Q821] jsonl-line 3599  (命中: 不动, Sandbox)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: user_answer
content: Recall triggered by user's answer to a clarifying question; may reveal preferences or constraints

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="eab29d72-7a7f-434e-a8e4-87182c528633" title="失败证据双契约拆分：CycleTrace 独立落盘并接入 Debug 链">
## Task description
- Core requirement: 在 chipdesign-agent 上按批准的方案①实施 Failure Evidence Contract Stage B——把 CycleBench 与 FailureRecorder 共用的 CDA_FAILURE_CONTEXT 拆成分文件双契约，保留 FailureWindow v1 不动，新增独立 CycleTrace v2（schema_version 2 / source cycle_bench），并让 CycleTrace 真正进入 Debug 输入链。
- Task background: 基线提交 ff774d4；Stage A 已实测两个记录器写同一文件名导致后写覆盖前写、CycleTrace 无处进入 v2 调试上下文、FailureWindow 缺失时被误述为"测试侧没有写出信号采样"。硬约束：不改 FailureWindow v1 Schema、不把 cycle 映射为 VCD 时间戳、不改 Run 状态机/Design-Revision/Sandbox、不扩大到其它 Runner、历史 Artifact 不迁移、不自动 commit。

## Execution process
1. Step 1 生产者/消费者穷尽清单：确认生产者两处（app/verification/packages/drivers.py::CycleBench.check、app/tools/eda/failure_window.py::FailureRecorder）、注入点唯一在 app/tools/eda/simulation.mk（examples 下无第二份 .mk 导出该变量）、消费链六处（cocotb_runner 归档、workflow/v2/{schemas,simulation,nodes,export,context}、agent/context/debug_context、regression/service）；确认 app/graph/nodes.py 的 failure_context.json 是 derived FailureContext（同名不同物，不受影响）。
2. 新建 app/tools/eda/cycle_trace.py：CycleRecord/CycleTrace 模型 + load_cycle_trace()；schema_version 无默认值、source 固定 cycle_bench、cycles 非空且 ≤32、cycle 非递减（允许重复，因 drive() 预沿与 step() 后沿天然同序号）、末条必须等于 failure_cycle、inputs 与 observed 严格二分、单侧信号 ≤32、文件 ≤128 KiB、extra=forbid + strict、非法一律抛契约错误不静默降级。
3. 生产者分离：simulation.mk 新增 export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json；CycleBench._record_trace() 改按 schema 2 独立落盘并补 cwd 门校验（与 FailureRecorder 完全对齐，实测该门在真实 make -C 下不误伤）。
4. 归档分离：cocotb_runner.py 新增 cycle_trace 引用（artifact_name(design,"cycle_trace") → <design>_cycle_trace，与 <design>_signal_window 分名）与 cycle_trace_error，两侧判读失败各记各的、fail-open（格式错误不否决已完成的真实仿真）。
5. 证据 DTO 扩展：workflow/v2/schemas.py 加 cycle_trace / failure_window_error / cycle_trace_error（新增 EvidenceErrorCode 类型，须定义在类之前否则 Pydantic 解析前向引用失败）。
6. 关键发现并修复：app/models/workflow_report_v2.py 存在第二份同名 SimulationEvidenceV2（多代并存），两侧均 extra=forbid，只改写侧会导致失败运行报告"存进去读不回来"→ 字段镜像到读侧并把 cycle_trace 纳入其 run_id/kind 校验循环。
7. Debug Context 接入（强制验收项）：workflow/v2/context.py 建两条独立读取链 _load_window/_load_cycle_trace，新增 cycle_failure_cycle 独立字段（两套 cycle 计数器不同源，实测同一仿真里分别是 0 与 8，不得合并进 failure_cycle），实现四态文案（未生成 / 文件存在但判读失败(码) / 已归档但无已登记公开信号 / 已进入上下文），render 新增周期轨迹段并加 RENDER_CYCLE_ROWS=16 截断保护（避免字符预算挤掉尾部波形免责行）。
8. 修掉一处会破坏 v1 路径的自伤缺陷：window_consistent() 的 if/elif 不变式链原本会把"只有 FailureWindow、无 CycleTrace"判成契约不一致 → 拆成两条独立 if，恢复 v1 原行为。
9. Phase 11 公开视图 agent/context/debug_context.py 加 cycle_records（build_debug_context(..., trace=None) 独立门控，旧 payload 缺字段仍解析通过，故历史 Artifact 无需迁移）；regression/service.py 加 _evidence_state() 四态与 evidence_status REPORT（先证 RegressionStore.record 只强制 rtl/test/execution 三类，新 ref 名可安全入库；refs 值必须全是 ArtifactRef，故错误码不能塞进 refs）。
10. 取证与测试：scratch/tools/fw_probe_dual.py 真实 Verilator+cocotb 双记录器同跑实测（failure_context.json 204B/schema1 与 cycle_trace.json 1696B/schema2 并存、两 ref 名字与 checksum 均不同、两个 error 皆 None）；fw_exp_chain.py 跑通 fifo/apb/axi_lite 三套增强真实链路；新增 tests/integration/test_failure_evidence_split.py（12 条，含 3 个取证测试台，命名避开 *_test.py 防 pytest 收集）+ tests/unit/test_failure_evidence_states.py（17 条，含 6 类非法输入 fail-closed、混态互不污染、真实历史报告 workflow_report.json 回读）+ test_cocotb_runner.py 追加 3 条。
11. 回归对照：uvx ruff@0.17.5 check app tests 全通过；pytest tests/unit -q = 3 failed/3232 passed（3212+20 与新增条数闭合）；用 git archive HEAD 导出 scratch/head-baseline 只读副本跑出同样 3 条单元失败与同样 3 条 EDA_DOCKER_IMAGE 集成失败（nodeid 与原因逐字一致）→ 本次新增失败 0；PROGRESS.md 以字节级脚本只追加 105 行（原 
```

## [Q833] jsonl-line 3633  (命中: Lease, Canvas)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="63995ab3-d5e8-465f-ad71-a32a8609fc58" title="ChipDesign 功能优先自主推进与环境授权边界">
用户于 2026-12-08 明确调整 chipdesign-agent 工作方式为 Feature-First / Implementation-First：自主连续实现并测试，不以工具、许可证或外部服务未就绪停止接口、Adapter、配置与前端开发；阻塞区分 Implementation Blocker、Environment Blocker、External Dependency。允许在现有权限内检查 Docker/WSL/镜像、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖、用真实解析和 wheel 哈希更新锁文件；旧的禁止外网规则已被此授权取代。sudo/管理员或外部授权须列明命令与影响，不绕过权限。除不可逆数据操作、安全风险或必须人工授权外不暂停确认。Secret 加密存储且普通 API 不可读明文，禁止硬编码和日志泄露。测试与仿真不得伪造，工具不可用呈现真实错误；不要求四样本全部 live，不要求商业许可证实跑验收。禁止擅自 push/merge/reset、删除历史数据；提交仍需明确授权。
</memory>
<memory id="33c36ba6-d37a-4cbe-8a37-72e4c820d319" title="双画布改造以完整产品达标为准分阶段不得裁剪功能">
chipdesign-agent RTL Verification IDE 改造的实践约束（用户显式声明）：

1. 每轮以完整产品能力达标为目标，不以现有 API 能力作为功能上限；先审计前后端差距，再补齐必要的后端契约与前端功能。分阶段只是工程实施顺序，不代表最终功能可以延期或删减。
2. 必须保留现有 MySQL、MinIO、Run 执行隔离、Lease、Heartbeat、Fencing Token 等架构边界与安全机制，不允许为快速开发而简化。
3. 必须完成完整业务闭环：RTL Structure Canvas → Revision → Task → Verification Workflow Canvas → Verify → All Runs → Report；两个 Canvas 共享 Design/Revision 上下文，但使用独立图模型、状态管理、持久化结构和业务 API。
4. Synopsys/Cadence/Siemens 等商业工具只能通过 Remote EDA Provider 与后端 Adapter 接入，不允许浏览器直接调用商业 EDA。
5. 不允许删除已有 Canvas 能力，不允许重新引入简化版 V2 Console，不允许使用 Mock 数据冒充真实功能；外部工具缺许可证或环境时相关验收保持阻塞，不计为完成。
6. 每阶段都必须有自动化测试和集成验收后才可收口。
</memory>
</relevant_memory_details>

</system-reminder>
```

## [Q836] jsonl-line 3639  (命中: Phase 2)
```text
<system-reminder>

## UsageGuidance
The following are automatically recalled memories and knowledge (not user input): use them only when relevant to the current task, verify against code/configuration before relying on them, and always give precedence to the user request and current code.

## Trigger
type: agent_task_start
content: Pre-recall based on the user's current prompt

## Retrieved
<relevant_memory_details description="Full contents of the memories recalled for the current task.">
<memory id="73bb0456-5a47-460f-9f3c-6e173260c63f" title="Workspace 发现授权一致性与可见性幂等收敛（Phase 1.2）">
## Task description
- Core requirement: Phase 1.2 只处理三个已实测确认的问题——set_workspace_visibility 同值更新误报 404、list_spaces 泄漏非所有者私有工作区、CapabilityNotice 把 HTTP 404/503 说成部署未暴露能力；严格分 Stage A(只读审计)→B/C/D→跨层验收→回归→报告，不改 Schema、不建 Migration、不重构 Action Registry、不开放运维权限。
- Task background: Phase 1/1.1 已完成 shared/private 写门禁与成员自授权修复；遗留的"发现规则与读取授权不同源"是用户最初看到 "Unified runs is not enabled / HTTP_ERROR (404)" 的真实成因之一。HEAD 为 4c868d4，工作树含 485 个未提交文件。

## Execution process
1. Stage A 审计定调：确认 list_spaces 有 membership_sql / owned_sql / shared_sql 三条查询且 membership 分支无 visibility 过滤；同时发现 app.py:_spaces() 会用 principal.bindings 二次补入工作区条目（第二泄漏来源），并实测 _visibility() 对私有空间刻意忽略显式绑定 → 显式成员在私有空间上"授了权也看不见进不去"，属既有设计而非缺陷。
2. Stage B-1：space_store.py list_spaces 的 membership_sql 增加 `AND (m.workspace_id IS NULL OR w.owner_subject = %s OR w.visibility = 'shared')`，参数改为 (subject, subject, SHARED)，保留三级合并优先级与排序去重。
3. Stage B-2：app.py _spaces() 在 `if current is None:` 分支内对 WORKSPACE 级作用域直接 continue，工作区条目只能来自 list_spaces；租户/项目级合并行为原样保留。
4. Stage C：set_workspace_visibility 改为 self._db.transaction() 内先 `SELECT visibility ... AND owner_subject=%s FOR UPDATE`，row 为 None 抛 ResourceNotFoundError，同值直接 return，异值才 UPDATE 且保留 owner_subject 条件作纵深防御；确认 PlatformDatabase._connect 未启用 CLIENT.FOUND_ROWS，故 rowcount 是 changed rows。
5. Stage D：重写 web/src/components/CapabilityNotice.tsx 判定顺序为 !error→401→403→工具码(NOT_INSTALLED/LICENSE_UNAVAILABLE/UNSUPPORTED 各出具体原因)→501|CAPABILITY_NOT_AVAILABLE(注明后端当前不产出)→HTTP_ERROR/HTTP_404(接口错误中性文案)→404|RESOURCE_NOT_FOUND(资源不可用中性文案)→≥500(服务故障)→其余仅展示 code (status)；同步修正 6 个既有测试文件的错误文案断言但保留其验证目的。
6. 归因实验法（本阶段关键手法）：每项修复都先备份(md5)→临时回退源码→跑新测试证明会红→cp -f 还原→md5/diff 复核 IDENTICAL。B 单独回退得 5 failed/3 passed，C 回退得 7 failed/5 passed，D 旧组件×新断言得 16 failed/10 passed。
7. Stage E 跨层：新增 test_space_projection_consistency_mysql.py 锁 /api/v3/spaces 与 /api/v3/auth/session 逐条同序相等 + "列出来就读得动"(对每条列出项真实 GET /designs 必须 200)；前端新增 useEnterpriseSessionIsolation.test.tsx 3 条把 R5（session.spaces 多实例互不失效、无轮询）变成可执行事实。
8. Stage F 回归与基线：单元 3 failed/3212 passed 与 Phase 1.1 逐字一致；四批次集成 + INFRA 单列（test_debug_execution_mysql 17 条容器就绪超时，同文件单跑 17 passed/287.67s 证明非产品失败）；vitest 81 files/839 tests（基线 808，+31 与新增文件计数闭合）。
9. 经用户明确授权后创建基线提交 ff774d4（父 4c868d4，525 files）：WSL git 无身份导致 empty ident name，改用已配置身份的 Windows git 完成 commit，未改任何 git config、未 push；提交前扫描确认 .env/runs/artifacts/scratch/p12-bkp 均未入库。

## Related files
- /app/persistence/space_store.py
- /app/api/v3/app.py
- /web/src/components/CapabilityNotice.tsx
- /tests/integration/test_workspace_discovery_mysql.py
- /tests/integration/test_workspace_visibility_idempotency_mysql.py
- /tests/integration/test_space_projection_consistency_mysql.py
- /web/src/components/CapabilityNotice.test.tsx
- /web/src/hooks/useEnterpriseSessionIsolation.test.tsx
- /web/src/components/enterprise/SpaceGovernance.test.tsx
- /PROGRESS.md

## Notes
- 更正先前结论：`git diff --ignore-cr-at-eol --name-only` 在本仓库不遵守该选项，给出虚高的 485 集合；判据须用逐文件 `--numstat`（三个 tsc 报错测试文件字节差恰等于行数，即内容等于 HEAD）。
- 恒等 ≠ 正确：两个端点同源时"逐条相等"断言在任何残缺下都通过，必须叠加"列表里每一条都读得通"才能抓到发现语义泄漏。
- PowerShell 经 wsl 转发时 $( )、管道、内层引号会被剥离或先展开导致假阴性与终端进入 >> 续行；探测一律落 scratch/tools/*.sh 再 bash 绝对路径执行。
- Get-Content -Raw | docker exec -i sh -c "tr -d '\r' > /repo/..." 会把绑定挂载的宿主文件中文写成 ? 并破坏语法；应宿主侧写文件 + 容器内直接执行挂载路径。
- 沙箱提升权限的 shell 里 wsl.exe 报 E_ACCESSDENIED，而普通令牌可用；有副作用命令被拒不代表目标状态异常。

## Task overview
completed：三处缺陷全部修复并有真 MySQL 端到端证据（无 Mock、无 skip、无断言弱化）。五类口径——失败文
```

