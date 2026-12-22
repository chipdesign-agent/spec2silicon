
## 阶段 4b 记录更正（2026-12-12，实测推翻"已删除"）

上面《阶段 4b 遗留边界》写"已执行动作：…删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件与 17 个依赖旧链的测试文件"。**该动作在仓库历史中不存在**：

| 核查 | 结果 |
|---|---|
| `git log --all --oneline --diff-filter=D -- app/api/v2/app.py app/workflow/v2/nodes.py` | **空**——任何分支上都没有删除这些文件的提交 |
| `git ls-tree -r --name-only HEAD -- app/api/v2 app/workflow/v2` | **24 个文件**（`app/api/v2` 6 + `app/workflow/v2` 18） |
| `git status --short -- app/api/v2 app/workflow/v2` | 空——工作树与 HEAD 一致 |
| `git log --oneline -- app/api/v2/app.py` | 最后修改是 `eab8047 phase-6`，之后无删除 |

结论：`app/api/v2/`（`__init__`/`app`/`runner`/`schemas`/`service`/`store`）与 `app/workflow/v2/`（18 个文件）**当前都在 HEAD 中**。记录与代码不符的成因未定（记录超前于代码，或删除发生在未合并的工作区），本轮不做推断。

连带影响（已落到 Phase 2C）：可达性审计把 `app/api/*/app.py` 一律当 root，因此 v2 闭包被判"可达"、不进岛清单；Phase 2C 因此没有把 `app/api/v2/store.py` 当作可删的兼容 shim 处理。"保留 `dependencies.py` 以维持 `verification_digest` 可复算"这一条不受影响（该文件确实在 HEAD 中）。
