## Workspace Phase 2c：集成证据回收 + TD-01 / TD-02 解除（2026-12-12）

按"全自主抉择后续任务"推进：先回收上一轮标为"待回收"的 `tests/integration` 全量证据，再解除两条已登记技术债务（TD-01 / TD-02）。**未 commit**（HEAD 仍为 `fbaffea`）；未动 TD-03 / TD-04 / TD-05、K1/K3 簇与前端 Canvas。

### 一、上一轮欠的集成证据（已回收）

上一轮把 `pytest tests/integration` 标为"待回收"，原因是后台 nohup 只留下进度点（`scratch/tools/it_after_2b1.log`）、没有汇总行。本轮前台重跑两次，取到完整汇总：

| 命令 | 结果 | 口径 |
|---|---|---|
| `python -m pytest tests/integration -q -p no:cacheprovider`（不设 `EDA_DOCKER_IMAGE`） | **3 failed / 93 passed / 313 deselected**，1386.52s | 3 条失败全部是 `ISOLATION_UNAVAILABLE`（`EDA_DOCKER_IMAGE 未配置：没有可信的沙箱镜像，不得假装已隔离`），与审计报告 §13.5 记录的既有环境阻塞逐条一致 |
| 同命令 + `EDA_DOCKER_IMAGE=cda-eda:6.9` | **96 passed / 0 failed / 313 deselected**，1557.23s | 镜像实测存在（`sha256:7de33034f3e0…`，2.0 GB），3 条隔离用例真实起受管容器通过 |

口径：这 3 条不是代码缺陷，而是 fail-closed 的设计行为（没有可信镜像就拒绝降级）。提供镜像后同一批用例真实通过，因此本轮不把它们继续记为"已知失败"。`storage_docker` / `mutation_real` / `docker_stress` 三组仍按 `tests/conftest.py` 的默认门禁不收集（313 deselected）。

### 二、TD-02：`/assets/*` 缺 immutable 缓存头（已解除）

根因（实测，非推断）：`starlette==1.10.0` 的 `StaticFiles.__init__` 签名只有 `directory / packages / html / check_dir / follow_symlink`——**`headers` 参数已被移除**（探测脚本 `scratch/tools/probe_static_headers.py`）。旧实现 `StaticFiles(directory=assets, headers={...})` 必然抛 `TypeError`，被 `except TypeError` 捕获后静默退回"无缓存头"的挂载；`b25900b` 引入的 fallback 正是把"功能缺失"变成了静默降级。

修法（`scripts/serve_web.py`）：

- 新增 `_ImmutableAssetFiles(StaticFiles)`，覆盖 `get_response`：只给 **200 / 206 / 304** 加 `cache-control: public, max-age=31536000, immutable`；404 / 405 不加，避免把一次"文件不存在"缓存一年。
- 删除 `try/except TypeError` 静默降级；Starlette 版本差异由子类吸收，不再靠"构造参数不被支持就当没这回事"。

测试（`tests/unit/test_serve_web.py` 由 12 例增至 15 例，新增三条）：

| 新增用例 | 钉住的契约 |
|---|---|
| `test_nested_asset_also_gets_immutable_cache` | 子目录里的指纹文件同样长缓存（Vite 按 chunk 拆嵌套目录） |
| `test_missing_asset_is_not_cached_as_immutable` | 404 响应不得带 immutable |
| `test_asset_cache_header_is_not_silently_dropped_by_starlette` | 头必须**真的出现在响应里**，而不是"挂载没报错" |

`pytest tests/unit/test_serve_web.py tests/unit/test_v2_retirement_phase2.py` = **19 passed**。

### 三、TD-01：`ConditionalObjectStore` 契约漂移（已解除，选测试装配层）

裁定依据（全部来自既有契约，不需要新决策）：

- `app/api/v3/app.py:252-258` 写明"企业 v3 运行服务要求 `CDA_STORAGE_BACKEND=minio+mysql`；local 仅用于显式注入依赖的单元测试"；
- 生产后端实现了原子条件创建（`app/storage/minio_backend.py:214`，`If-None-Match: *` 单次 PUT，显式拒绝降级到无条件 PUT）；
- 因此 `UnifiedArtifactBytes` 的 fail-closed 在生产不会误伤，漂移只存在于"单测注入纯本地 `ArtifactStore`"这条路径。

因此选择**测试装配层**修复，而不是给本地存储实现条件创建原语：后者会把"统一证据"能力扩大到纯本地部署，与上述既定契约冲突，属于扩大产品能力面。改动（`tests/unit/test_legacy_history_api_v3.py`）：

- 为该用例注入最小条件创建后端替身 `_ConditionalBucket`（只提供装配所需最小面，docstring 明确"不冒充真实 MinIO"）；
- **新增反向断言** `test_v3_app_factory_refuses_store_without_conditional_create`：不支持条件创建的后端必须让 `create_v3_app` fail-closed（`ConfigurationError`），防止将来有人放宽 `UnifiedArtifactBytes`。

`pytest tests/unit/test_legacy_history_api_v3.py` = **9 passed**（原 8 + 新增 1）。

### 四、测试、静态检查与漂移复核

| 命令 | 结果 |
|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** |
| `uv tool run --offline ruff check scripts/serve_web.py tests/unit/test_serve_web.py tests/unit/test_legacy_history_api_v3.py` | **All checks passed**（`scripts/` 整体另有 14 条既有 E402，不在门禁范围、也非本轮改动文件） |
| `python -m pytest tests/unit -q -p no:cacheprovider` | **3315 passed / 0 failed**，134.19s |
| `python -m pytest tests/integration -q -p no:cacheprovider`（带 `EDA_DOCKER_IMAGE=cda-eda:6.9`） | **96 passed / 0 failed / 313 deselected**，1557.23s |
| `bash scratch/tools/check_digest_drift.sh` | 工作树 6 个 digest 与上一轮 §五 记录**逐字相同**（fifo `95b5cb06…` / async_fifo `1eece08b…` / apb `0ba5bab2…` / uart `9f771c85…` / spi `bb4bc353…` / axi_lite `6724a5d5…`），文件数 74/75/75/78/78/75 不变 → **本轮零额外漂移**（改动全在 `scripts/` 与 `tests/`） |

计数闭合：上一轮 `tests/unit` 为 **2 failed / 3309 passed**；本轮回收 TD-01 / TD-02 两条失败并新增 4 条用例（3 + 1），`3309 + 2 + 4 = 3315`，无其他变化。

归因证据：两条修复前的真实失败断言都留在 `scratch/tools/unit_after_2b1.log`（`assert 'immutable' in ''` 与 `ConfigurationError: 统一证据需要支持原子条件创建的远程对象存储`），同一环境、同一用例修复后通过。

### 五、技术债务状态

| ID | 状态 |
|---|---|
| **TD-01** | **已解除**：测试装配层修复 + fail-closed 反向断言 |
| **TD-02** | **已解除**：Starlette 1.x 无 `headers` 构造参数 → 子类显式下发，不再静默降级 |
| TD-03 / TD-04 / TD-05 | 未动，仍按上一轮登记的解除条件 |

> 编号提醒：本节的 TD-01 / TD-02 指《Workspace Phase 2b（续）》§六 的登记项，与 `docs/tech-debt.md` 里同名的回归证据条目无关。

### 六、本轮没做的事

- **未 commit**（提交仍需明确授权）；HEAD 仍为 `fbaffea`，工作树在上一轮 17 项变更之上新增本轮 3 个文件改动。
- 未动 TD-03 / TD-04 / TD-05、未动 K1/K3 簇、未动前端 Canvas、未改 Schema、未跑 migration、未清孤儿表。
- 未改任何 RTL / Reference Model / 既有测试断言语义；新增断言只落在 `tests/unit/test_serve_web.py` 与 `tests/unit/test_legacy_history_api_v3.py`。
- 未清理 scratch；本轮取证产物：`scratch/tools/it_recover.log`、`it_iso_retry.log`、`it_full_iso.log`、`unit_after_td.log`、`digest_after_td.out`、`probe_static_headers.py`、`ruff_gate.log`、`ruff_touched.log`。
