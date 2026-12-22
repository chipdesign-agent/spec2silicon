## Workspace Phase 2d：2b-2 裁决与实施、TD-03 / TD-05 解除（2026-12-12）

按"先裁决，然后推进"的授权：先对 2b-2 范围与 TD-03 终态做裁决（落 `docs/architecture/execution-infrastructure-design.md` §7），再实施可执行部分。**未 commit**（HEAD 仍为 `fbaffea`）；未动 TD-04 与 K1/K3 的接线。

### 一、裁决（先于实现）

| 议题 | 裁决 | 依据 |
|---|---|---|
| TD-03 定性 | **接线前置条件，不是现役缺陷** | 三处 `get_environment_registry()` 调用点全在生产不可达簇（K1/K3）；现役执行路径是 `HostSandboxController` + `ManagedDockerExecutor` + 统一执行镜像 ID，不读该注册表 |
| "启动期注册内置环境" | **否决** | 内置 4 条环境的 `image_digest` 是全零占位：`lifecycle.provision()` 拿 `pinned_reference` 去 `resolve_image(pull=False)` 必然失败；`managed_provider.probe_tool()` 更是**基于声明返回 `status="OK"`、不做任何真实探测**——注册占位环境等于让"工具可用"变成伪造结论（红线 2） |
| TD-03 终态 | **库读 + 真实 digest + 占位 fail-closed** | 环境事实源是 `EnvironmentStore`（MySQL）；执行/探测拿到 `source != mysql` 或占位 digest 必须拒绝；`probe_tool` 不得凭声明冒充实测 |
| 2b-2：合并两套重复模型 | **做** | `MountSpec`/`RuntimeMountSpec`、`ContainerRef`/`RuntimeContainerRef` 字段完全相同，以现役 `app.sandbox.models` 为权威，K2 与既有测试靠别名继续工作 |
| 2b-2：`HostSandboxController` 收敛为唯一 Docker 实现、生产改走 `RuntimeAdapter` | **不做** | 会改变现役执行语义（镜像、fencing、日志预算），且当前没有任何生产业务层消费 `RuntimeAdapter`，收益为零、风险不零；随 K1/K3 真正接线时一并做 |
| K1/K3 接到 MySQL 环境库 | **不做** | 会同时激活一等 `SandboxInstance` 实体，与 Workspace Phase 2 结论 3 冲突 |

### 二、实施（后端）

| 文件 | 变更 |
|---|---|
| `app/sandbox/environment.py` | 新增 `PLACEHOLDER_IMAGE_DIGEST`、`ExecutionEnvironment.is_placeholder`、`require_executable_environment()`（占位或非 ACTIVE 抛 `ConfigurationError`）；`create_builtin_environments()` / `register_builtin_environments()` docstring 写明"占位示例，生产禁止启动期注册" |
| `app/sandbox/lifecycle.py` | `provision()` 选到环境后强制 `require_executable_environment()`，不满足转 `LifecycleError("环境不可执行: …")` |
| `app/sandbox/orchestrator.py` | `_select_environment()` 两条路径（指定 / 按 capability·tool）都过 `_require_executable()` |
| `app/tools/eda/managed_provider.py` | `probe_tool()` 改为**只在可执行（非占位）环境里选**；全部候选都是占位时返回 `NOT_INSTALLED`；保留声明式语义但 `reason` 标注"未在容器内实测" |
| `app/sandbox/runtime_adapter.py` | `RuntimeContainerRef = ContainerRef`、`RuntimeMountSpec = MountSpec`；`DockerRuntimeAdapter` 去掉两套模型互转（create/start/inspect/sample/capture_logs/stop/remove/list_managed 直接透传）；`verify_resources` 形参标注修正为 `RuntimeContainerRef` |

实施过程中实测到的一条既有缺陷（修复前）：`find_by_tool()` 按注册顺序返回，**占位内置环境排在真实环境之前**，`probe_tool` 会选中占位环境并返回 `OK`——`tests/unit/test_sandbox_lifecycle.py::test_probe_known_tool` 原本就是靠这条顺序"碰巧"通过的（全局注册表单例被 `test_environment.py::test_register_builtin` 污染）。

### 三、实施（前端，TD-05）

`web/src/pages/ImplementationCanvasPage.tsx` + `web/src/i18n/I18nContext.tsx` + 新增 `web/src/pages/ImplementationCanvasPage.test.tsx`：

- 环境区块不再"有数据才渲染"：只读失败（含 503）显示 `role="alert"` 的可见降级提示，不再 `.catch(() => {})` 静默吞掉——**503 与"没有环境"不再长得一样**；
- 展示 `source`：库事实显示 Platform database，内置示例显示 Built-in example 并附"占位定义，不是已登记的执行环境"说明；
- 环境卡片里原先遮蔽翻译函数的 `t` 形参改名为 `tool`；
- 新增 4 条前端用例（503 可见错误 / 库事实 / 内置示例带占位说明 / 空清单明确文案）。

### 四、测试与门禁

| 命令 | 结果 |
|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** |
| `python -m pytest tests/unit -q` | **3323 passed / 0 failed**，136.09s（上一状态 3315 → 新增 8 例：environment 4 + lifecycle 2 + orchestrator 1 + runtime_adapter 1） |
| `python -m pytest tests/integration -q`（带 `EDA_DOCKER_IMAGE=cda-eda:6.9`） | **96 passed / 0 failed / 313 deselected**，1539.78s（与改动前基线逐项一致，零回归） |
| `bash scratch/tools/check_digest_drift.sh` | 6 个 digest 与上一轮逐字相同（fifo `95b5cb06…` … axi_lite `6724a5d5…`）→ **零额外漂移**（`app/sandbox/*` 不在指纹闭包内） |
| `npm run test`（web） | **82 files / 843 tests passed**，48.85s |
| `npm run build`（web） | **PASS**（821ms，仅既有 chunk 体积警告） |
| `npm run typecheck`（web） | **FAIL（既有）**：23 条错误全部落在 `src/api/ideProjects.test.ts`（9）、`src/api/workspace.test.ts`（13）、`src/components/ErrorBoundary.test.tsx`（1）；`git status -- web` 证明这三个文件本轮一字未改，本轮新增/修改的三个前端文件零错误 |

### 五、技术债务状态

| ID | 状态 |
|---|---|
| **TD-03** | **已解除可执行部分**：占位环境不得进入执行/探测（三条调用点全覆盖）；库读接线仍属 K1/K3 接线范围 |
| **TD-05** | **已解除**：`source` 与只读故障在 UI 上可见 |
| TD-04 | 未动（`InstanceStore` / `MySQLSandboxLeaseStore` 仍调 `ensure_schema()`，归 2b-4） |
| **TD-06（新登记）** | `app/tools/eda/managed_provider.py` 仍写死 `fencing_token=1,  # TODO: 从调度层获取真实 fencing token`：K3 一旦接线会破坏 fencing 语义。本轮不改（改它会让 K3 的 submit 路径 fail-closed，属扩大范围）；解除条件是 K3 接线时从调度层取真实 token |

### 六、本轮没做的事

- **未 commit**（提交仍需明确授权）；HEAD 仍为 `fbaffea`。
- 未做 2b-2 的后半（`HostSandboxController` 收敛 / 生产执行路径改走 `RuntimeAdapter`）、未把 K1/K3 接到 MySQL 环境库——两者按 §7.4 裁决推迟到真正接线时。
- 未修 web `typecheck` 的 23 条既有错误（只登记）。
- 未改任何 RTL / Reference Model；未改 Schema、未跑 migration、未清孤儿表、未动历史数据。
- 取证产物：`scratch/tools/unit_after_2b2.log`、`it_after_2b2.log`、`digest_after_2b2.out`、`ruff_2b2.log`、`web_test.log`、`web_build.log`、`web_typecheck.log`、`probe_eol.py`、`infra_doc_tail.md`、`update_infra_design_doc.py`。
