# 平台整改阶段 10：整体 e2e 状态报告

> 历史阶段报告：结论只反映当时验收范围；当前状态以 [PROGRESS.md](../PROGRESS.md) 为准。

## 结论

**跳过：整体联调未执行，不通过整体验收。** 本报告由阶段 11 收尾生成，只登记真实证据与缺口。
阶段 4–8 尚未实施，阶段 9 专项回归报告未产出，阶段 2 的 PyJWT[crypto] 锁定与真实 OIDC 验签仍受 BLOCKER-008 阻塞。
因此不能把旧 `tests/e2e`、阶段 3 的 4/4 或前端 506 例换算成阶段 10 全部通过。

本表按任务要求分为 **9 个验收组，阶段 10 整组通过 0/9、执行 0/9**。
这是收尾核对分组，不是已收集的子用例数；子用例清单必须在真正阶段 10 开始时固定，未执行项不缩分母。
不使用真实密钥或外网，不伪造模型连接、迁移回滚、脱敏或浏览器证据。

## 验收组与缺口

| 组 | 必需验收 | 阶段 10 状态 | 已有证据及不能替代的部分 |
|---|---|---|---|
| 1 | none 模式向导 → 详情 → 运行比较 | 未执行 | 旧 API/前端有测试；阶段 6 四步向导、详情与比较改版未交付 |
| 2 | local_token 管理员/普通用户的权限与配额 | 未执行 | 阶段 2 启动、一次性令牌与授权单元已验证；未完成设置中心与页面级角色/配额联调 |
| 3 | 独立 Worker PASS、缺 XML 负例、旧新 verdict 一致、network=none | 未执行整体验收 | 阶段 3 真实四门禁 4/4，见 progress；未从统一向导/投影路径完整重跑 |
| 4 | Mock 模型加密保存、连接、默认选择与画布 AI 热生效 | 未执行 | 阶段 7 的密文设置、轮换与 DB 优先配置未实施；现有 replay/本地桩不证明此链路 |
| 5 | Mock bridge/MCP 切换，外部口头成功但缺 XML 不 PASS | 未执行 | 协议契约拒绝无原生证据；实际执行后端适配与切换未装配 |
| 6 | 迁移 → 新读/回退 → 回滚，页面与逐节点/Artifact 对账一致 | 未执行 | 旧 Artifact 导入/verify 有历史记录；不是阶段 4 元数据收敛迁移，无 down/逆向历史映射 |
| 7 | 全应用深浅主题与 Ctrl+K（含画布） | 未执行 | 既有画布截图/基准是历史；阶段 6 全页面与阶段 9 专项回归未完成 |
| 8 | 公开响应、SSE、页面、日志的敏感词/秘密零匹配 | 未执行 | 阶段 5 白名单脱敏未完成，现有 health/报告仍含部分存储标识；不能声称零泄漏 |
| 9 | 实际构建哈希/UTC 时间与遗留记录齐全 | 未执行阶段 10 | 阶段 11 单独记录当前构建；没有整体 e2e 执行会话与固定子用例清单 |

## 可复核的阶段 3 证据（不计入阶段 10 分子）

实现提交：`7cfc865`（`phase-3: isolated worker and native simulation evidence`）。
受控本地报告：`scratch/p3-accept-efb46e2add264c03a208cbb387d56c1d/report.json`，acceptance=passed。

- 企业正例 `cd9a50b5d4b4457685ea5808fe99429d`：FINISHED/PASSED，results_xml_verified，tests=7/failures=0/skipped=0/expected=7。
- 缺证据负例 `c88052ee04674b809ddb334309ac059f`：退出 0，FINISHED/BLOCKED/evidence_invalid，results_xml/counts/verdict=null。
- 旧 fifo visible 与企业同设计均 7/0/0/PASS；两次受管容器 network_mode=none。
- attempt=1/fencing=1；XML、execution.json 与 verdict 归档并事务落库；observed CPU/内存为 null，不补造采样。
- 镜像/原生 XML checksum 与工具版本见 `COMPAT.md` §17、Git 历史中的 [progress](progress.md) 阶段 3。

这是单阶段后端验收，未验证新向导、统一鉴权、统一运行投影、迁移回滚、设置中心或所有浏览器页面。

## 阶段 11 检查与构建的引用边界

当前测试基线与构建溯源见 [PROGRESS.md](../PROGRESS.md)；本报告引用的旧阶段全量结果保存在 Git 历史中的 [progress](progress.md)。
即使仓库现有 `tests/e2e/test_api_e2e.py` 在这次全量 pytest 中通过，它也只证明其真实 HTTP/仿真/下载断言，
不扩张为上表未实现的整体验收。pytest JUnit 汇总不是 Cocotb 原生 results.xml，二者不得互相替代。

全仓 lint 仍红；部署手册的服务/迁移命令是操作示例，不是阶段 11 重新启动、迁移或回滚的证据。

## 重新验收的必要前置

1. 完成阶段 4 元数据/鉴权/投影收敛与闸门迁移，保存逐条对账清单和可恢复备份，不删除旧表旧列或移动对象。
2. 完成阶段 5–8 的白名单脱敏、资源/临时工作区、控制台、加密设置与后端适配；不得用临时关闭鉴权/放宽 XML 期望值通过负例。
3. 补阶段 9 `canvas-regression.md` 与专项真实浏览器证据，保持草稿不自动上传、不执行 EDA。
4. 解决离线 OIDC 依赖锁定；真 IdP 联调需单独批准环境，不以当前 health 200 宣称登录成功。
5. 固定九组的子用例、配置、构建哈希/时间；逐项保存真实执行结果、截图和失败原因，再更新本报告与阶段状态。

## 仍关闭或不可用的开关

- 验收阶段 3 时：auth=none、storage=minio+mysql、legacy_api=false、private_break_glass=false；本报告未重新探测常驻服务。
- `CDA_PLATFORM_LEGACY_API=1` 正式入口拒绝启动；不能当迁移回滚开关。
- 阶段 4 新读/双写开关、阶段 7 加密/热生效、阶段 8 bridge/MCP 切换无可用实现，不臆造环境变量。
- WebGL 是 UNSUPPORTED 占位，UI 固定 Canvas 2D；`@xyflow/react 待移除`，本次保留依赖与旧草稿兼容结构。

最终状态：阶段 10 **跳过（依赖未满足）**；报告交付不代表验收完成，不合并、不推送。
