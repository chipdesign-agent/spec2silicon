
## Workspace Phase 2C 收口与 v2 记录更正（2026-12-12）

### 一、Phase 2C 正式收口

Phase 2C（A 级历史实现清理）**删除 0 个文件**，结论与逐项证据见上一节与 `docs/architecture/execution-infrastructure-audit.md` §7。三项待裁决（A1 的 1,013 行连带 B2、A4 的 801 行与 `docs/decisions.md` P14 的"保留"是否仍有效、v2 源码去留）在裁决前不再推进删除。本阶段未改任何 `app/`、`tests/`、`scripts/`、`web/` 源文件，未 commit。

### 二、v2 记录矛盾：实测结论（短收尾）

| 核查 | 结果 |
|---|---|
| `git log --all --diff-filter=D -- app/api/v2/app.py app/workflow/v2/nodes.py` | 空——没有任何分支删除过这些文件 |
| `git ls-tree -r --name-only HEAD -- app/api/v2 app/workflow/v2` | 24 个文件（`app/api/v2` 6 + `app/workflow/v2` 18） |
| `git status --short -- app/api/v2 app/workflow/v2` | 空——工作树与 HEAD 一致 |

因此 PROGRESS/BLOCKERS 中"阶段 4b 已删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件"（含本文件《历史专题索引》里"`app/workflow/v2/` 执行源码已于阶段 4b 删除，仅留 `dependencies.py`"）**与仓库历史不符**。`BLOCKERS.md` 已追加同名更正注记。成因未定，本轮不做推断，也不据此扩大清理范围。

### 三、下一项功能开发：P6 前端接线（起点）

P6（服务端只读侧）已交付 10 个 GET 路由（报告游标分页与服务端过滤、详情、跨代次比较、testcases / formal / synthesis / coverage / mutation、波形索引与窗口），并明确写着"**前端尚未接入本轮新端点**：`web/src/api/` 里没有任何 `/reports` 客户端，`ReportsList` 仍是「仅作用于已加载的 ≤100 条」的本地过滤。服务端能力已就位，接线与实机浏览器验收是下一轮"。

本轮从这一条继续：把已就位的服务端报告端点接进前端（服务端分页/过滤、跨代次比较、结构化子资源、波形索引与窗口），不新造服务端能力。
