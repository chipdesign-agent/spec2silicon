# New run 字段与请求契约

平台整改阶段 6 的向导与专家模式共用 `consoleForm → validateForm / validateCapabilities → buildRequest`。能力声明含 `console_wizard=true` 才启用向导；旧服务保留专家兼容模式。前端不改服务端必填规则。

## 来源相关字段

| 来源 | 第三步所需内容 | 请求行为 |
|---|---|---|
| registered Specification + registered RTL | 验证包与注册参数；无需额外需求或 LLM mode | 空需求转换为 `Verify the registered <design> specification.`，不会修改注册 Specification 或 Golden 语义 |
| registered Specification + inline / bundle RTL | 候选 RTL 文本或文件包 | 同一注册需求转换；所有源文件继续执行大小、路径与身份校验 |
| generate RTL | 需求；模型模式可选 | 不自动填需求；初始 RTL 生成使用模型，仍须真实仿真 |
| llm Specification | 需求；模型模式可选 | 不自动填需求；Pydantic Structured Output 与有限重试仍在后端 |
| structured Specification | Specification JSON、注册参数 | 当前 API 仍要求需求，不能省略；JSON 行为与接口必须匹配注册 Profile |

明确输入的短需求不自动替换。服务端要求 trim 后至少 8 字符、最多 4000 码点；inline RTL 最多 64 KiB UTF-8；bundle 最多 32 文件、每文件 1 MiB、总计 8 MiB。所有增强能力先核对服务端声明，声明不等于工具已安装。

注册来源无需为了初始规格与 RTL 输入模型配置；失败后自动 Debug 仍遵循原运行选项及服务端 LLM 配置，不保证整个失败修复流程绝不调用模型。

## 默认值与预设

- 默认值不变：seed `20261112`、timeout `1800` 秒、debug attempts `2`、trace `none`；assertions、coverage、mutation、formal、synth、schematic、backend 初始关闭，PDK 空。
- Resource profile 未选时请求不携带该字段，沿用服务器默认；显式请求仅允许 `small / medium / large`，不能提交 CPU、privileged、信任或 Docker 参数。实际资源以该次运行记录为准，服务器上限可能进一步收敛。
- Quick check：关闭所有可选验证与后端检查，清空 Formal 任务及 PDK；不改变随机种子、超时或 Debug 次数。
- Full verification：启用 assertions、coverage（report-only，无隐式阈值）、synth，以及当前 Profile 已注册且不超过服务器限额的 Formal 任务；不自动启用 mutation、schematic、backend 或选择 PDK。工具缺失可能阻塞，不能算通过。
- 确认步骤只列与该设计默认请求不同的字段，其余在 All request fields；预览来自实际提交的同一请求构造函数。

## 草稿与错误

草稿只保存在浏览器本地，键为 `cda.new-run-draft.v1`；只保存表单白名单及 bundle 的 path/role/text，不包含连接令牌或模型 key、不上传。URL 预选与 Clone 优先于草稿。存储被禁用或配额不足时明确提示；错误枚举或结构不合法的草稿不恢复。

校验错误同时显示在相关分区和提交汇总；汇总可返回对应步骤，数值字段定位具体输入。服务端 422 原始字段位置与消息保留，并可跳转。专家模式不另建请求结构。

## 企业接线边界

现有 `/v2/runs` 为完整 RTL 工作流，`/api/v3/.../jobs` 为登记命令作业队列；v2 请求与 JobSubmitRequest 不能直接互换。企业排队原因必须来自实际 Job 记录，SSE 必须绑定授权空间及记录 ID；不能因全局企业功能可用而把普通 v2 运行伪装成企业作业。

已接入的只读观测（`EnterpriseRunPanel`）：

- 面板只在能建立企业会话时渲染；没有会话时只提示需要登录（链接 `/enterprise`），不请求 `jobs`。
- 队列视图按授权空间读取最近 200 条 Job，显示排队数量，并写明“本表单提交的是工作流，不是已登记的企业命令”。
- 运行详情只显示明确关联该 run 的 Job（`job_id === runId` 或 `base_run_id === runId`）；没有关联就直说最近 200 条里没有关联，不从全局可用推断资源。
- 关联 Job 显示 state / outcome / reason / 批准的资源档位，事件流绑定 `execution_id`（缺失时退回 `job_id`），实际资源放在折叠区，缺失字段显示 not recorded。
- 面板写明这些是独立的受管执行，其结果不替代本工作流的仿真证据。

本机没有 v3 企业服务（`/api/v3/*` 返回 503），验收时企业面板不可见；上述接线只有组件测试覆盖，未做真实企业数据验证。
