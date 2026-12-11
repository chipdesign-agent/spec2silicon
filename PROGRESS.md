# PROGRESS.md — 当前进度与真实验收索引

> 本文件只维护当前有效状态、最近真实验收、未完成项和专题索引。
> 历史 Phase 的逐条命令与失败尝试保存在 Git 历史中，不再堆叠在正文。
> 所有 PASS 必须来自真实执行；未执行、工具缺失或证据不完整一律如实标注。

## 完整双画布 RTL Verification IDE（新计划）

新计划处于实施中，计划文件保持不动。旧「v3 产品化前端」完成记录只代表历史范围，不能证明本轮完整 IDE 已完成。

### P0：契约与可重复基线（2026-12-03）

状态：基线阶段通过；P1–P7 尚未实施完成，23 组产品需求全部保持 `pending`，不将下面的回归结果计作新功能验收。

- `config/ide_acceptance.json` 固定 IDE-001…023 的来源、页面/API/验收点与既有回归测试去向；保护 20 个 Canvas/波形测试文件、3 组历史能力迁移和 11 个统一迁移 checksum。
- `app/api/v3/ide_contract.py` 实现新媒体类型协商、独立双 Draft precondition、Verify 必填 Task/Plan/Revision/input checksum、强 ETag（428/412）、操作幂等身份、50/200 分页边界、HMAC keyset cursor。cursor 绑定 scope/actor/resource/filter/sort，不代替授权。**公共契约尚未接入产品写入口**，由后续领域服务逐项装配；旧 409 和旧 DTO 保留。
- `python -m app.persistence.migrate schema-dry-run --profile scratch` 新增显式只读 CLI：检查 checksum、迁移前缀、缺表、无标记表、未知迁移；不调用 apply/MinIO/迁移凭据。检查范围明确为 marker 与表存在性，ALTER/列/索引恢复标为需要进一步 review，不能作为生产迁移授权。
- 冻结旧 Revision identity/hash/原始字节/compile_order fixture；以真实 Controller 生成的 OpenAPI 冻结 Design/Task 的 50 个 schema、12 个路径摘要。新增测试保护旧契约，未知 schema/缺绑定不会被新 DTO 静默接受。
- 本轮新增 49 个单元用例、1 个独立 MySQL 集成用例；未修改旧迁移 DDL、测试/Reference Model、既有 Canvas 源码、实时库/桶或用户账号。进入本轮时大量未提交修改保持原状，不归为本轮工作。

| 命令（WSL Python 为 `/home/aw/.venvs/cda/bin/python`） | 真实结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p0-unit.xml` | **1940 passed**，73.61s；修改前基线为 1891 passed | `scratch/ide-p0-unit.xml` |
| `python -m pytest tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker -p no:cacheprovider --junitxml=scratch/ide-p0-migration-preview.xml` | **1 passed**，15.72s；一次性 MySQL 的仅 SELECT 账号，真实写入被 1142 拒绝；迁移前后预检无写入，半迁移不补标记 | `scratch/ide-p0-migration-preview.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**；新增代码两轮风格检查发现的泛型写法/超长行已修正后全量复验 | 本轮终端输出 |
| `npm --prefix web run typecheck` | **PASS** | 本轮终端输出 |
| `npm --prefix web run test -- --reporter=dot` | **47 files / 432 tests passed**，31.66s | 本轮终端输出 |
| `npm --prefix web run build` | **PASS**，829 modules，732ms；Monaco 大 chunk 警告保留，未提高告警阈值 | 本轮终端输出 |
| `python scratch/tools/verify_v2_retirement_phase0_runtime.py` | 独立 MySQL/MinIO/API/Worker/Docker 的真实 FIFO XML **7/0/0**，checksum/manifest/容器关联验证通过，测试容器均清理 | `scratch/v2-retirement-phase0-runtime-bebebe2c1959/verification.json`、`run-manifest.json`、`results.xml` |

真实 Run：`e8eb1e027fa14857a4337e6a8d602ba8`；Revision：`1302618ce8244068b2e8db2b516351b8`；XML checksum：`sha256:f309fa6f1f76a57151ca06478ff00aa6092c992234a0d0867d67e8d9307fb6e2`；Manifest v4 checksum：`sha256:eab8e3728fae311f56029f08a9aaba8cce691592c67608071198fedcdfa447ce`。

边界：该 Run 仍走既有单阶段 profile，Task/Plan 为空，只是 P0 兼容执行基线，**不是新完整绑定闭环**。测试 session 由隔离装配签发，不是 OIDC IdP 验收。未执行本轮浏览器、商业 EDA、live Agent、全套非单元 pytest、生产迁移/恢复或性能 soak。P1 接续双草稿存储与 unified_12/13，需实现逐语句 DDL 重入和真实 MinIO/双 CAS 验收。

首次 WSL 执行被沙箱 `Wsl/Service/E_ACCESSDENIED` 阻止，取得外部执行权限后同一命令成功，不算业务失败。Windows CRLF 使默认 `git diff --check` 报行尾空白；仅以命令级 `-c core.whitespace=cr-at-eol` 复验通过，未改 Git 配置、未批量重写文件换行。

### P1：资产存储、双草稿与 Revision 核心服务（进行中）

状态：**部分实现并通过下列验证，不是 P1 退出门禁通过**。计划文件未修改；P2–P7 未因此完成。所有数据库/对象测试均使用随机生成凭据的一次性 MySQL/MinIO，不读取用户存储环境文件，不迁移实时库，不更改账号。

已实现：
- 追加 `unified_12_asset_metadata`、`unified_13_structure_revision`；旧 11 个迁移内容与 checksum 不变。新表正文只保存 ArtifactRef/摘要；源码和结构分别拥有不可变版本与 CAS head，Revision 附件仍关联既有统一 ledger。
- `table_layout.py` / `reentrant_migrations.py` 以声明式列、索引、外键、表选项核验真实信息架构；同数据库全局锁、独立 autocommit、逐语句 started/verified 检查点处理 DDL 隐式提交。已有错误形状、步骤摘要漂移、缺表拒绝自动接管。此恢复保证针对新声明式迁移，**不代表旧 ALTER 已补齐所有宕机窗口**。
- Source Draft schema4 与 `rtl-structure@1` 分离；保留原始 UTF-8 字节、compile_order、配置与旧 toolchain；布局/折叠/备注改变 document checksum，不改变 semantic checksum。层级、方向、位宽、多驱动、路径、跨 Design 引用与有界验证资产均复验。
- `DraftAssetService` 显式迁移旧草稿、权威对象读取、独立保存/历史读取。先上传/校验对象，再事务 CAS、写版本和审计；迁移期间旧草稿变化会拒绝切换，事务失败仅留下未引用对象。已切换 Design 的旧保存/新提交被 authority 守卫拒绝，未迁移对象保持原行为。
- `DesignSnapshotIdentityV2` 固定源码、结构双摘要、生成器/映射摘要、约束与验证附件摘要；identity1 算法/fixture 保持原样。只有约束摘要而缺正文引用的历史草稿可读，但不能冒充完整新 Revision 提交。
- `AssetRevisionService` / `AssetRevisionStore` 在同事务校验两个草稿 version/checksum、ledger head、附件/文件索引和审计。Commit 幂等绑定 scope/Design/actor/操作/请求：同键重放原 Revision，换正文 409，不同显式键即使内容相同也产生新历史节点；读取与重放均重新验证权威对象。
- Restore preview 不发布新对象；Restore 服务只推进双草稿、不推进 Revision head；恢复后显式 Commit 才创建新节点。旧 identity1 无固定结构时明确 `legacy_absent` 并要求确认清除当前图。未知 schema、数据库 head/版本摘要漂移、远程缺失/损坏均 fail-closed。
- `DraftAssetService.create` 空白/批准模板新建：同事务登记 Design、metadata、双草稿 version 0/head 与审计；父工作区行锁串行化同键并发，幂等回执经 `IdeOperationStore`，重放返回原设计，同 design_key 换幂等键是业务冲突。模板按批准 registry 复制 Golden 原始字节并校验摘要，不改测试、不声称已生成或已验证。幂等键绑定在对象上传之前，缺键/非法键不产生孤立上传。
- `DesignMetadata` / `AssetDesignCreate` / `AssetDesignPatch` / `AssetDesignView` 有界产品属性；Design ETag 覆盖共享 Design 行与 metadata 版本，旧入口改名/改状态/推进 head 也会失效。`patch_design` CAS 编辑名称/描述/分类/标签/状态，归档后除显式恢复 active 外拒写；`adopt_legacy` 保留用户已填 metadata 并推进版本。HTTP 侧 `POST W/designs`、`GET/PATCH D` 已接入统一 IDE 协商路由（真会话/RBAC/CSRF/强 ETag/If-Match/幂等键）。
- `DraftAssetService.migrate_legacy_batch` 分批迁移 workspace 内 legacy 草稿（§4.5 回填）：按 (updated_at, design_id) 排序逐 Design 复用 adopt_legacy 原子切换；归档与已切换 authority 不选中；并发已完成的记 skipped，其余领域异常逐条记录 design_id 与原因，remaining 反映真实未迁移数；批次大小限 1..500，可重入直到 remaining 稳定后人工处理 failed 项。暂为服务级能力，管理端点未开放。
- ZIP 导入预检与确认应用（§5.2）：`AssetImportService` + `POST D/imports`、`GET D/imports/{id}`、`POST D/imports/{id}/apply` 三路由（统一 IDE 协商、真会话/RBAC/CSRF/强 ETag/幂等键，原始正文流式限额）。预检按安全链解析归档（拒绝 Zip Slip、symlink/设备文件、加密成员、BZIP2、路径大小写碰撞、非 UTF-8 与超额：40MiB 归档/512 条目/32MiB 累计/单文件 1MiB/32 文件），内容寻址上传归档对象（kind ARCHIVE）并登记 `unified_13b_import_sessions`（稳定投影+摘要，FK design_id 显式前缀索引）；conflicts/warnings 按当前草稿动态计算不入库、不参与摘要。应用时重解析归档并复验预检摘要，再按内容寻址上传源码合并草稿（双 CAS 保存）；overwrite 需显式，生成映射文件不可被导入覆盖，大小写不同冲突按归档路径替换；幂等回执独立事务登记，同键重放原结果，同键换请求 409。apply 的 If-Match 绑定请求体声明的期望草稿版本（`source: DraftPrecondition`），与 commit/restore 同构：真实 DB CAS 与幂等回放都在领域服务内完成，草稿推进后的同键重试仍读回原回执。

最新验证（WSL Python `/home/aw/.venvs/cda/bin/python`，离线依赖；无 EDA 结果冒充）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p1-unit.xml` | **1975 passed**，68.26s；包含旧 1940 项与新增 35 项 | `scratch/ide-p1-unit.xml` |
| `python -m pytest tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker -p no:cacheprovider --junitxml=scratch/ide-p1-storage.xml` | **25 passed**，117.57s；20 项双草稿/Revision、4 项迁移恢复、1 项只读预检 | `scratch/ide-p1-storage.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- app/design app/persistence app/models tests/support/unified_mysql.py tests/unit/test_draft_assets.py tests/unit/test_asset_revision_identity.py tests/integration/test_asset_migrations_mysql.py tests/integration/test_draft_assets_mysql.py COMPAT.md PROGRESS.md` | **PASS**；保留已有 LF/CRLF 提示，不改 Git 配置；未跟踪新文件由 Ruff/pytest 实际加载验证 | 本轮终端输出 |

新建设计与 metadata（2026-12-03 会话）追加验证：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p1-unit-after-create.xml` | **2013 passed**，82.86s；含新建/metadata 契约 9 项 | `scratch/ide-p1-unit-after-create.xml` |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider` | **28 passed**，45.04s；新增 4 项：原子新建/幂等重放/design_key 冲突/缺工作区、批准模板字节复制、metadata CAS/归档恢复/共享字段失效、adopt 保留旧 metadata 与 checksum 损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py -q -m storage_docker -p no:cacheprovider` | **15 passed**，75.34s；新增 2 项：HTTP 新建（空白/模板/缺幂等键 422/重放 200/冲突 409/ETag 一致/黄金文件原文）与 Design PATCH（428/422/412/归档 409/恢复 active/viewer 403/未知设计 404） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**（修正路由 2 处超长行、测试 try/except-pass 与 1 处超长行后复验） | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- app/design app/api/v3/ide_designs.py tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/unit/test_asset_design_metadata.py` | **PASS** | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider`（批量迁移追加后复跑） | **29 passed**，48.52s；追加 1 项：健康迁移/损坏 checksum fail-closed 逐条记录/归档与已迁移不选中/重入 remaining 真实/limit=1 与越界拒绝 | 本轮终端输出 |
| `python -m pytest tests/unit -q ... --junitxml=scratch/ide-p1-unit-after-batch.xml` | **2013 passed**，75.29s（服务层追加批量迁移后全量复验） | `scratch/ide-p1-unit-after-batch.xml` |

ZIP 导入（2026-12-04 会话）追加验证：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_import.py -q` | **18 passed**，8.11s；解析安全链 8 种危险路径参数化、symlink/加密位（手改 header flag）、UTF-8 与限额、合并决策（冲突/overwrite/生成映射保护/casefold 替换需显式 entry/blank 多源需 entry/未知 entry 拒绝）、回执损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider` | **32 passed**，48.57s；新增 3 项：预检/应用/同键重放/过期 CAS 412、冲突 409 与 overwrite（生成映射保护/legacy 409/归档 409）、远程篡改 checksum 拒绝与预检投影篡改拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **53 passed**，243.44s；新增 2 项 HTTP 导入：预检 201/GET 一致/空正文 422/缺 If-Match 428/缺幂等键 422/成功应用/幂等重放/服务层过期 CAS 412/冲突 409 加 overwrite、legacy authority 409 与 Zip Slip/非 ZIP/错误入口 422；13b 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | 初轮 **2030 passed / 1 failed**：`ArtifactKind` legacy OpenAPI 基线漂移（见下）。护栏脚本证实 schema 漂移仅此一项、path 零漂移后显式刷新 fixture，复验 **2031 passed**，72.97s | `scratch/refresh_ide_baseline.py`、本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（ide_designs.py、ide_design_schemas.py、asset_import.py、asset_schema.py、两个集成测试文件、单测与 fixture）均不在告警清单 | 本轮终端输出 |

生成映射闭环（2026-12-04 会话，继同日 ZIP 导入）：结构图 → RTL 候选预览/确认应用（计划 §P1）：`AssetGenerationService` + `POST D/structure/validate`、`POST D/generate`、`GET D/generations/{id}`、`POST D/generation-applications` 四路由。转换层拒绝 External Block/层级/inout/位宽与端口超限；预览调真实注入 LLM（生产 build_llm(env)，未配置 fail-closed），候选正文与逐文件生成映射（kind GENERATION_MAP）内容寻址上传，会话投影摘要入库；应用走源码+结构双 CAS、会话一致性复验（预览摘要/语义摘要/候选重读校验）、divergence 检测（人工修改生成文件需显式 overwrite 并报告 divergent）；幂等回执：预览同键同请求读回同一会话（HTTP 200）、应用同键读回原回执，换声明即换请求 409。

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_generation.py -q` | **9 passed**，2.95s（初轮 2 failed 见失败留痕）；转换拒绝边界（外部块/合法层级文档/inout/1024 位宽/空端口/空画布）、合并决策（新增候选/冲突需 overwrite/divergence 报告/blank 自动入口/多源需 entry/未知 entry）、冲突与警告投影、回执损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py::test_generation_preview_apply_replay_and_stale_cas -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.40s；结构草稿写入 → 预览（requirement 路径/同键重放同会话）→ 应用（binding 摘要与语义一致/幂等重放同键同请求读回/换声明 409）→ 新预览后旧源码声明 412、旧结构声明 412 → 不 overwrite 冲突 409 重试仍 409 → legacy authority 409 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py::test_http_generation_validate_preview_apply_and_idempotent_replay -q -m storage_docker -p no:cacheprovider` | **1 passed**，28.19s；HTTP 新建空白设计 → validate 空画布诊断 → 写入结构草稿 → lint 零 issue → 预览 201/缺幂等键 422/同键重放 200 同 ETag/GET 一致 → 应用缺 If-Match 428/成功/同键重放 200/过期声明 412 → 二次生成不 overwrite 409 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **55 passed**，248.43s；13c GENERATION_SESSIONS 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | 初轮 **2039 passed / 1 failed**（`ArtifactKind` 基线漂移，见失败留痕）；护栏确认仅 GENERATION_MAP 一项、path 零漂移后显式刷新 fixture，复验 **2040 passed**，77.29s | `scratch/refresh_ide_baseline.py`、本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（asset_generation.py、ide_designs.py、ide_design_schemas.py、asset_schema.py、两个集成测试文件、单测、fixture）均不在告警清单 | 本轮终端输出 |

真实集成覆盖：每条新 DDL 后/完成 marker 后故障重入、全局锁与形状漂移拒绝；空缓存重建服务后 MinIO reload；同版本并发写只有一个赢家；Commit 上传之后任一草稿变化都拒绝；同幂等键并发提交只生成一个 Revision；迁移/保存/提交/恢复审计故障回滚；对象 IO 不进入业务事务；跨 scope/base Revision 拒绝；旧提交/恢复入口保护；旧无图恢复确认；恢复后再 Commit；未知 schema、正式引用损坏与缓存不降级。

失败留痕：初轮迁移测试 **3 passed / 1 failed**，新增断言误用了异常 `.details`，已改为项目实际 `.context`；下一轮组合 **4 passed / 1 基础设施失败**，一次性 MySQL 未在原 60 秒门禁内就绪。后续原门禁、原断言下先复验 **12 passed**，扩展 Revision 后 **15 passed**，最终上述 **25 passed**，未延长超时或跳过失败。新增代码的 Ruff 超长行/条件写法已修正；未更改 RTL/Reference Model/旧 hash 断言。中途 1940/1975 项通过记录不替代此处最新完整结果。

新建/metadata 集成初轮 **13 passed / 2 failed**，均为测试脚本自身错误：黄金文件比较误用 `read_text`（universal newline 丢失 CRLF，改为原始字节解码）；legacy 视图断言写在 adopt 之后（移到独立会话的 adopt 之前）。实现代码未为通过测试而更改，修正后同一文件 **15 passed**。另将 `create` 的幂等键绑定提前到对象上传之前，缺键 422 不再产生孤立上传。批量迁移测试初轮 2 次失败：工厂 `_record` 的固定 design_key 在同 scope 冲突（改用唯一 design_key），`DesignRecord` 是 dataclass 误用 `model_copy`（改用 `replace`）；实现代码未变。

ZIP 导入初轮：一次性容器 setup 两次 `docker run` 失败——Docker Desktop 未运行（`dockerDesktopLinuxEngine` 管道不存在）；手动启动 Docker Desktop 并等待引擎就绪（29.9.3）后原命令重跑通过，非代码或断言问题。单测加密位用例初版失败：stdlib zipfile 写入会重置 flag_bits，改为手工改写 local/central header 的 general purpose flag。表 `unified_13b_import_sessions` 定义初版 ValueError：FK design_id 非复合 PK 前缀，补显式前缀索引。集成断言 3 处修正：compile_order 基于错误的 3 文件假设、entry_suggestion 双源应为 None、tamper 用例初版只改本地缓存被 path_of 回源 MinIO 抵消（改为覆盖远程对象并断言 checksum 拒绝——正是权威回源防篡改的验证路径）；实现代码未为通过测试而更改。`entry_suggestion` HTTP 断言写反（归档为单 source+header，建议应为该 source 而非 None），修正测试断言。`ArtifactKind` 新增 `ARCHIVE` 枚举成员（本分支为导入归档工件所需，仅组件枚举新增成员，无任何路径/载荷变化），按基线测试设计显式刷新 `tests/fixtures/ide_legacy_openapi.json` 的该 schema 摘要，护栏脚本固定“除 ArtifactKind 外零漂移”约束。apply 路由初版用 `current()` 以实时 DB 状态校验 If-Match，使幂等重放在 HTTP 层不可达（重试必 412）；按 restore 既有模式改为请求体声明前置条件 + 领域服务先回放后 CAS，服务层签名与既有存储集成测试不变。

生成映射初轮：单测 2 failed——结构拒绝边界三个子 case（层级/1024 位宽/空端口）的文档构造被 StructureDocument 自身校验先拒绝（跨层连线需 scope_id==子块 parent_id；改端口破坏连线一致性），改为构造合法层级文档（连线两端同为父块子块）与脱离连线的块变体触达服务层检查，实现未改；merge 用例暴露**服务层真实缺陷**——`applied.pop(file.path)` 构建 merged 时消耗被替换路径，随后的旧 binding 过滤用已被掏空的 dict，同名替换后“生成映射的文件路径重复”，修复为 pop 前固化 casefold 路径集合过滤（探针定位 merge1 成功/merge2 失败）。存储集成初轮 3 failed：`_upload_candidate` 误把 DiagramGenerateView 级字段当 CandidateFile 属性（改为签名接收 view）；幂等重放断言误用推进后的声明同键调用（幂等语义正确返回“幂等键已用于不同请求”409，改为原始声明重放并补 409 断言）；第二个预览 requirement 6 字符低于 8 字符下限被模型校验拒绝（加长文本）。HTTP 集成初轮 2 failed：空画布断言失败（adopt 迁入 legacy canvas 使画布非空，改为 HTTP 新建空白设计走真实空画布路径）；generate 同键重放返回 201（lookup 实际命中，路由静态 status_code=201，GenerationSession 加 replayed 标记、重放时降为 200 与 create 契约一致）。`ArtifactKind` 新增 `GENERATION_MAP` 枚举成员（仅组件枚举新增成员，无路径/载荷变化），护栏确认后显式刷新 legacy OpenAPI fixture。

P1 收尾三项（2026-12-04 会话，继生成映射闭环）：Project 级 metadata 与活动、identity2 在旧消费者中的显式适配、批量迁移管理端点。

* **Project metadata/活动**：`ProjectMetadata/Patch/View/ActivityItem` 模型 + `AssetProjectStore`（`platform_project_metadata`，unified_12 既有表首次接入）；metadata 只存产品属性，活动真相是同事务写入的 `platform_audit` 行（scope_level='project'），查询只读审计不建第二份账；counts 为 `platform_designs`/`platform_workspaces` 实时投影。IDE 路由 `GET/PATCH /api/v3/projects/{tenant}/{project}` + `/activities`，`Action.EDIT_PROJECT`（PROJECT_ADMIN）+ 审计集合 + If-Match ETag（版本+checksum CAS）。
* **identity2 显式适配**：`DesignService.verify_revision_record` 读 manifest 后显式分派——schema 2 拒绝并指认 `AssetRevisionService.read`，未知 schema 拒绝，identity1 不受影响（旧链不再落入模糊的哈希重算失败）；`DesignIndexService` 新增 `revisions` 注入点，rebuild 按 manifest schema 走分派读取（identity2 走双草稿权威校验后投影 `index_rows`），生产装配在统一模式注入 `AssetRevisionService`。
* **批量迁移管理端点**：`POST .../designs/migrate-legacy`（`Action.MANAGE_ASSETS`，Idempotency-Key 必填，limit ≤50 保证回执有界）；回执走 `IdeOperationStore`（同键同请求读回原批次，`replayed` 标记）；新增 `insert_once`（独立事务 + 仅吞 1062 主键冲突，同键并发先到者为准，迁移本身可重入）。

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_revision_identity.py -q` | **17 passed**，3.13s；新增 legacy verify 的 schema 分派（identity2 显式拒绝/未知 schema 拒绝/identity1 落到文件校验不误伤） | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.90s；Project metadata CAS 推进/过期 412/审计即活动流/真实 counts、identity2 legacy 链显式拒绝、rebuild 分派读取后删索引行能整版修复且重跑干净 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py::test_http_project_metadata_and_batch_migration -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.44s；Project GET/ETag 稳定/PATCH 缺 If-Match 428/成功/activities、迁移缺幂等键 422/唯一 legacy 设计迁移/同键重放 replayed=true/非管理主体 403 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **57 passed**，200.48s；13c 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | **2041 passed**，70.35s（legacy OpenAPI 基线零漂移，未刷新 fixture） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | 初轮 1 处 `Header` 未用 import，移除后 **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（asset_project.py、ide_projects.py、ide_designs.py、ide_design_schemas.py、service.py、file_index.py、design_index.py、ide_operations.py、app.py、三个测试文件）均不在告警清单 | 本轮终端输出 |

P1 收尾初轮集成 2 failed：单测进程内先断言 Project 计数再建数据（view 在 create 之前，改为 identity2 段先建设计/工作区再断言真实 counts）；`PROJECT_ADMIN` 不能绑 workspace 级作用域（client_for 对该角色补 project 级绑定 + workspace 级 DEVELOPER 保底），403 用例改用无管理员绑定的新主体且先设工作区 SHARED 可见性（private 工作区对非成员是 404）。rebuild 报告断言初版误读 `consistent` 语义（=本次巡检未发现 dirty，修复后仍为 False），改为断言 `rebuilt_revisions==1` + 重跑干净。实现代码未为通过测试而更改。

P1 已全部完成：Project 级 metadata 与活动（审计即活动流）、identity2 在旧文件索引/legacy 读取链中的显式适配（执行链此前已统一 ledger 感知）、批量迁移管理端点（服务级 + HTTP 幂等回执）。Design 域新 API 已接入统一 IDE 路由并有真会话集成测试，但前端产品页面（七页面工作区、Design 列表/模板入口）尚未接入，属于 P2 范围，不能宣称用户产品路径已可用。未执行本轮浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P2：七页面设计工作区（进行中）

状态：**Project 产品信息页、Design 列表页、空白/模板/ZIP 导入三入口，以及统一 IDE 路由接线已实现并通过下列门禁；结构画布已完成「草稿链路 + fail-closed 策略」与工作台外壳（左右面板可折叠、分隔条调宽、全屏、布局偏好持久化），见下方《结构画布》小节；七个 Design 一级页面（Overview / Canvas / Files / Revisions / Tasks / Runs / Reports）已共用同一 `DesignShell` 布局并全部有测试，见下方《七页面 Layout》小节；Revision 文件对比已接本地 Monaco DiffEditor，见下方《Revision 并排 Diff》小节；未保存改动的离开确认已在 Files 与结构画布上接线，见下方《dirty 守卫》小节；上述六项（模板建 Design、两次 Revision 提交、ZIP 导入、服务端 diff、Monaco 并排 Diff 挂载、结构画布与 dirty 守卫）已在真实统一实例 + 真实浏览器会话上跑过一轮集成取证，并修出一个 Reload 不重新播种的真缺陷，见下方《P2 集成证据》小节**；以上均不代表 P2 退出门禁通过：当时列出的四个余项里，`UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 已在 P3 建出（见下方《P3》小节），而 legacy 四页签仍在草稿编辑器里、Runs/Reports 只按浏览器窗口收窄、并排 Diff 的像素级外观未经浏览器截图确认，这三条仍未解决；P4–P7 未实施。计划文件未修改。前端门禁在 Windows 侧 `web/` 执行，后端门禁在 WSL 执行；所有数据库测试仍使用一次性 MySQL/MinIO，不读取用户存储环境文件、不迁移实时库。

已实现：

- 游标密钥：新增 `CDA_IDE_CURSOR_KEY`（≥32 字节 base64 或 64 hex），未配置时列表端点 fail-closed 返回 500 `CONFIGURATION_ERROR`，不复用 `CDA_SECRET_KEY`，不签发未签名游标。游标 HMAC-SHA256 签名并绑定 scope/主体/过滤/排序，按 `(created_at, design_id)` 或 `(head_seq, design_id)` 稳定 keyset；`limit` 默认 50、上限 200；回执 `{items, next_cursor, has_more, count}`。
- 契约：`GET W/designs`（q/status/category/tag/sort/limit/cursor）与 workspace 级 `GET W/design-templates`（避开 legacy `/designs/{design_id}` 抢占）；模板目录只投影批准 registry 与固定规格，不暴露仓库路径。
- 存储/服务层：`DraftAssetStore.list_designs` + `DraftAssetService.list_designs` / `approved_templates`；设计视图 JOIN `platform_unified_design_heads` 取权威 head，`head_seq` 不再从 legacy 侧推断。
- 两处后端修复：① `COUNT(*)` 与 keyset 条件分离（原先复用含游标锚点的 where，翻页时 count 逐页缩小）；② head 权威 JOIN 修正。
- 前端：`api/ideDesigns.ts`（IDE v1 业务模块，Accept 固定 `application/vnd.chipdesign.ide.v1+json`，会话/CSRF/401/错误体与 legacy 同源）、`api/enterprise.ts` 的 `ide(space)` 命名空间（调用方显式 Accept 优先）、`hooks/useOperationKey.ts`、`components/design/ZipImportPanel.tsx`、`pages/DesignsPage.tsx`、`pages/DesignOverviewPage.tsx`，以及 `WorkspaceFlow` 的 `designs` 与 `designs/:designId/overview` 路由。
- Revision 历史端点：新增 `GET D/revisions`（`limit` 1..200 + 签名游标，按 `seq` 降序稳定 keyset，回执 `{items, next_cursor, has_more, count}`，`count` 恒等于 `count_revisions`）。新增 `AssetRevisionStore.list_revisions_page`：与 `get_revision` 同口径、**不过滤** `operation_kind` —— `DesignStore.list_revisions` 在 ledger 下会套用 `_ordinary_revisions`（仅 `operation_kind='commit'`），把 restore-commit 产生的 Revision 从历史里抹掉，而单读能读到它们；列表与单读口径不一致会让 head 可能不在历史里。`IdeRevisionSummaryView` 只投影账本行，不读 manifest、不返回文件字节。
- Project 产品信息：`api/ideProjects.ts`、`components/ProductSessionContext.ts`、`pages/ProjectDetailPage.tsx`（真实计数、可访问工作区、Recent Designs、Needs Attention、Recent Results、活动流、metadata 编辑带 If-Match）与 `App.tsx` 的 `/projects/:tenant/:project` 路由。
- Revisions 页：`pages/DesignRevisionsPage.tsx` + `WorkspaceFlow` 的 `designs/:designId/revisions` 路由；`api/ideDesigns.ts` 新增 `revisions` / `revisionDiff` / `restorePreview` / `restore` 与 11 个 DTO，`post<T>()` 专用于无请求体的写操作（预检仍是 POST + CSRF，不降级为 GET）。恢复严格用 `restore-preview` 返回的 ETag 作 `If-Match`，body 用同一份 `current` 双草稿 version/checksum（客户端无法自算 `restore_etag`）；`requires_legacy_absent_confirmation` 时必须额外勾选才可提交；恢复只替换草稿，不创建 Revision。Overview 不再声称「无 revision 列表端点」，改为指向 Revisions 页的真实链接。
- Files 页：`pages/DesignFilesPage.tsx` + `WorkspaceFlow` 的 `designs/:designId/files` 路由；文件树（`components/design/FileTree.tsx`）+ `components/design/RtlEditor.tsx`（浏览器走 Monaco，测试/加载失败降级为纯文本编辑，CAS 语义不变）。写入前置条件分两类：**已有文件**（保存/重命名/删除）用文件级 ETag；**新建文件**与**整草稿回写**（入口文件、编译顺序）用整草稿 ETag —— 新文件尚不存在，拿不到文件级 ETag；整草稿回写必须原样回传刚读到的完整清单（含 `artifact`），只改 `entry_file` / `compile_order`。逻辑路径按段 `encodeURIComponent`（斜杠保持为分隔符）。入口文件不能直接删除（需先将另一文件设为入口，否则服务端 422），页面明示并禁用删除按钮；删除必须显式勾选确认。Revision 模式（`revision_id` 查询）下所有写入口禁用，文件内容来自 `GET D/files/{path}?revision_id=`，并提供 `GET D/exports?revision_id=` 导出。Overview 的 Files 区块新增指向 Files 页的真实链接（汇总表是只读的）。
- 结构画布（IDE v1 structure draft）：新增 `pages/DesignCanvasPage.tsx` 与 `lib/blockdiagram/structure.ts`；`WorkspaceFlow` 的 `CanvasRoute` 拆为 `CanvasRoute`（仍负责 `rememberDesign` 与 `?task=/?plan=` 透传）+ `DesignCanvasEntry`（按 `draft_authority` 分发编辑器）。`api/ideDesigns.ts` 新增 5 个方法：`saveStructureDraft`（PUT `D/structure/draft`，body 是**原始** `rtl-structure@1` 文档而非视图包装）、`validateStructure`（POST `D/structure/validate`，无请求体）、`generate`（POST `D/generate` + `Idempotency-Key`，键随同一段需求文本复用）、`generation`（GET `D/generations/{id}` 重读预览）、`applyGeneration`（POST `D/generation-applications`，If-Match 绑定刚读到的**源码**草稿 ETag，与请求体声明的 version/checksum 同源）。转换器 `readStructure` 严格解析不可信草稿，`structureProblems` 按与服务端同口径的规则做保存前预检（跨层级、位宽不匹配、方向反转、多驱动、悬空端点、同层重名、成环、`io` 缺方向、非法标识符、order 漏项、侧表 `external_source`、configuration ≤64 键 / ≤8 KiB），`docToStructure` 将服务端 `configuration` 侧表原样往返。
- 结构画布工作台外壳：新增 `hooks/useCanvasShell.ts`（左右面板折叠 + 右栏宽度 clamp 到 240..640、默认 320、步长 24；布局偏好存 `cda.canvas.shell`，首次挂载只读不写盘，写失败置 `remembered=false` 由页面显式报警；坏存储整体忽略而非部分采纳）与 `useFullscreenWorkspace`（状态只认 `document.fullscreenElement`，不认「我调用过 API」；浏览器不暴露 Fullscreen API 时返回说明文案而非假装成功）；`DesignCanvasPage` 的三栏容器改为 `canvas-shell`（网格变量驱动，折叠即 44px，不依赖 `:has()`，与既有 `.ws-main` 同思路但自己持类名），竖直分隔条 `role="separator"` 带 `aria-valuenow/min/max`，支持键盘 ±24 / Home / End、指针拖动、双击复位；工具栏增加全屏与 `Reset panel layout`（仅在偏离默认宽度时可用）。
- 七页面 Layout：新增 `components/design/DesignShell.tsx`（`DESIGN_PAGES` 七条 + `designPageHref`；导航是真实 `<Link>` 而非 tablist，故用 `aria-current="page"`；只有路由已存在且能读到真实数据才允许进入 `DESIGN_PAGES`）；`WorkspaceFlow` 新增 `designs/:designId/tasks`、`designs/:designId/tasks/:taskId`、`designs/:designId/runs`、`designs/:designId/reports` 四条路由；新增 `pages/DesignTasksPage.tsx`（列表 + 详情，详情页直接复用 `VerificationTaskPanel` 里 `export` 出来的 `TaskDetail`，不复制计划/ CAS 行为）、`pages/DesignRunsPage.tsx`（`DesignRunsPage` / `DesignReportsPage`，复用 `RunTable` / `ReportsList`）；Overview / Canvas / Files / Revisions 四页改为套 `DesignShell` 并删掉各自的 breadcrumb+header；`ReportView` 与 `VerifyPanel` 的验证上下文深链改指 `UD/tasks/:taskId?plan=`。
- Revision 并排 Diff：新增 `components/CodeDiff.tsx`（本地 Monaco 装配的 `createDiffEditor`，只读、`renderSideBySide`、`automaticLayout`、**`ignoreTrimWhitespace: false`**（RTL 里的缩进与行尾空格变化是有意义的改动，不能沿用 Monaco 默认值），两个 `createModel` 产物在卸载时显式 dispose，主题跟随根节点）与 `components/design/RevisionFileDiff.tsx`（按 diff 响应里的 `before`/`after` revision 各读一次 `GET D/files/{path}?revision_id=`；`omitted_reason === "binary"` 时不提供文本对比且零请求；`added`/`removed` 只读存在的一侧；`text_changed: false` 说明只是元数据变化）；`DesignRevisionsPage` 的文件变更项接上该组件，并把服务端 hunks 从裸 `<pre>` 改为 `HunkLines` 着色（`+`/`-`/`@@` 行前缀 → `diff-add`/`diff-remove`/`diff-hunk`，正文不改写）；`styles.css` 新增 `.monaco-diff-host` / `.revision-file-sides` 等 8 条规则。
- dirty 守卫（未保存改动的离开确认）：新增 `hooks/useUnsavedGuard.ts` 与 `components/UnsavedChangesDialog.tsx`。实测 `react-router-dom@7.18.6` 的 `useBlocker` 在声明式路由下直接抛 `useBlocker must be used within a data router.`（本应用是 `<BrowserRouter>` + 嵌套 `<Routes>`），因此守卫改在 **document 的捕获阶段拦 `<a>` 点击**：只拦同源、普通左键、非 `target` / `download`、且 pathname 与当前路由不同的链接，`preventDefault()` + `stopPropagation()` 后把目标地址交给确认条，用户选「Discard and continue」才真正 `navigate()`；关页与刷新走 `beforeunload`。`DesignFilesPage` 用它包住三类会抹掉编辑框正文的动作（离开本页、FileTree 换文件、Browse 切 Revision），`DesignCanvasPage` 的结构画布用它包住离开本页（画布不写本地草稿存储，离开即丢全部本地编辑与撤销栈）。`styles.css` 另加 4 条 `.unsaved-guard*` 规则（未复用无样式的 `button-danger`）。

边界（不得当作已完成能力）：

- 列表排序只支持 `created_at:*` 与 `head_seq:*`，不支持 `updated_at`（受 `CursorPosition` 契约限制）。
- `category` / `tag` 过滤参数服务端已支持，DesignsPage 未在 UI 暴露（只暴露 q / status / sort）。
- Revision 列表不读 manifest：不返回 `identity_schema` 与结构 presence，二者只能由 `GET D/revisions/{id}` 判定；`manifest_identity_required` 是账本行原样投影。
- `limit == 200`（`REVISION_LIST_LIMIT`）时无法多取一条探测下一页，`has_more` 退化为「满页即可能还有下一页」，可能多一次空页。
- Overview 仍只显示 head Revision；完整历史在 Revisions 页。
- 画布按 `draft_authority` 分发：`assets` → `DesignCanvasPage`（IDE v1 结构草稿），其余 → legacy `DesignCanvas`。两套草稿共用同一设计 URL、靠 Accept 头分流，所以分发要额外读一次 IDE 契约；authority 读失败时显示错误，**不猜**一个编辑器上去。`UD/canvas` 因此每次多一次设计详情读。
- 结构画布表达不了的构造（`external` kind、pinned `external_source`、顶层 `inout`、`inout` 端口）整体只读并逐条列出原因，**不发出任何写请求**；不做「忽略该块后继续编辑」这种部分降级。
- 读不回 `rtl-structure@1` 的草稿直接报错，不退化成空画布 —— 否则一次 Save 就会把看不到的内容抹掉。
- 生成面板读写的是**已保存**的结构版本，画布未保存的改动不参与 validate / generate；apply 前重新读源码草稿，版本已动则拒绝并停手。
- `canvasAdvice`、AiAssistant、运行步骤属 legacy Canvas 端点，未接入结构画布；结构画布的生成入口只有 `POST D/generate` + 预览 + apply 这一条。
- 画布 clamp（width ≤1024、note ≤200）与服务端标识符/总量规则不完全同源，因此保存前跑 `structureProblems` 预检并禁用 Save，而不是靠 412/422 兜底。
- 外壳的调宽只在 jsdom 下验证了**键盘**路径：`PointerEvent` 不存在，指针拖动分支（`onPointerDown` / `window` 上的 `pointermove`/`pointerup`）未被任何用例执行，双击复位同样只测了触发回调；`:fullscreen` 的真实视觉效果与 `Escape` 退出未经浏览器验证，用例只断言了「状态来源是 `document.fullscreenElement`」与「无 API 时不谎报」。
- `components/blockdiagram/ProjectExplorer.tsx`、`RightRail.tsx`、`CanvasToolbar.tsx`、`WorkspaceDock.tsx`、`WorkspaceTopBar.tsx`（共 ~1494 行）**当前无任何 import、无任何测试**，是早期 RTL Canvas v3 阶段留下的孤儿组件；结构画布用的是自写的 `CanvasExplorer` / `RailSplitter`，不是这几个。本轮决定**不删除也不接线**（保留历史、不拿它当作已完成的可折叠面板），去留归 P4 验证画布一并处理；若届时确认不用，删除时必须先说明为何不违反「旧测试去向」条（这五个组件本就 0 条测试）。
- ZIP 导入前端流程：建空设计 → `POST D/imports` 预检 → 用户确认（冲突需显式 overwrite）→ apply（重新读草稿取 version/checksum/ETag 作 If-Match，加 Idempotency-Key）。
- Files 页只做文件与整草稿层面的操作：**不**做单文件级 `compile_order` 局部补丁（服务端只有整草稿 `PUT D/draft`），也**不**展示未接线的能力（无单文件 diff、无文件级历史、无重命名冲突预检）；412/409 统一提示「草稿已被他人改动，刷新后重试」。
- Files 页的 Revision 浏览只读，且不提供 Revision 文件的写入入口（服务端同样拒绝）；Revision 列表（Files 页下拉）只取前 20 条，更早的 Revision 需去 Revisions 页翻页。
- 七页面 Layout **没有拆掉 legacy 四页签**：`DraftEditor`（非 `assets` authority）仍走 `DesignWorkspace` 的 Design / Revisions / Verification / Runs 四个 tab。曾尝试在 `CanvasRoute` 把 `?tab=verification|revisions|runs` redirect 到新页，**已回退**：legacy `RevisionHistory` 走 `/restore-commit`，与新 Revisions 页的 `restore-preview` 不是同一条链路，在 legacy 画布退役前强行 redirect 会让「确认式恢复」在 UI 里无路可走（当时直接打中 5 个用例）。现在只保证**新建的深链**走合法页面。
- `UD/runs` 与 `UD/reports` 的按设计收窄发生在浏览器：`GET W/runs` 只有 `limit`（上限 100）、没有 design 过滤参数（`app/api/v3/unified_runs.py:134`），所以页面只能声明「只覆盖最近 ≤100 条里的本设计 Run」；服务端查询属 P6。空表措辞已限定为「在已加载窗口内」，不作为「从未跑过」的证据。
- 计划里的 `UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 在 P2 轮未建，**已在 P3 建出**（两条路由 + 验证画布页 + Verify 预检页）；任务详情页的「New run from this task」仍指向 legacy `UD/designs/:id/run?task=&plan=`（那是已有真实提交与资源审批逻辑的唯一入口），本轮不在新页复制一份提交页。
- `DesignShell` 只包 `DesignCanvasPage`（结构画布）分支；legacy `DraftEditor` 仍用 `DesignWorkspace` 自带的 header，所以同一 `UD/canvas` URL 在两种 authority 下的面包屑不同。
- 并排 Diff 的**差异计算与组件挂载已经真实浏览器验证**（见《P2 集成证据》：两个真实 Revision 的 hunks 正确、`.monaco-diff-editor` 四容器齐备、console 0 error）；但**像素级外观仍未确认**——原生浏览器视图报 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，截图拿不到，且 jsdom 依旧不实例化 `CodeDiff`（`MODE !== "test"`），并排渲染无任何自动覆盖。
- 并排对比每次展开都重新读两份全文（无缓存）：服务端 diff 端点本来就不含正文（只有预算内的 hunks），这是数据源限制而不是前端省略；因此 hunks 行仍保留在页面上，作为无需额外读取即可看到的证据。
- dirty 守卫**拦不住浏览器前进/后退（POP）**：声明式路由下没有 blocker 能力，POP 发生时组件已卸载，本地编辑随之丢失；`beforeunload` 只覆盖关页与刷新，且弹条文案由浏览器决定、不可自定义。要覆盖 POP 必须整体迁到 `createBrowserRouter` + `RouterProvider`，那会让现有几十个自带 `<MemoryRouter>` 的页面测试失去 data-router 上下文，属独立改造，本轮未做。
- 结构画布的守卫已在真实浏览器里命中（弹条、文案、Keep editing 后仍停在本页且改动未丢），但 **Files 页的守卫只在 jsdom 里验证过**：Monaco 走 EditContext 输入通道，CDP 合成键事件进不了 model，浏览器侧无法制造「编辑器内改动」这个前提（对照实验里普通 `<input>` 能收键），见《P2 集成证据》。
- 守卫只挂在两个 IDE 页面（Files / 结构画布）；legacy `DraftEditor` 的 `?tab=` 编辑器仍只有状态提示“Unsaved local edits”，无离开确认——它按计划在 P4 随 legacy 画布一并退役，不在这里补第二套。
- 守卫只认锚点点击：代码里直接调 `navigate()` 的跨页入口不经过它。目前此类入口都在同一页面内且已改走 `guard.request()`；以后新增跨页写入口时必须显式走守卫，否则等于绕过确认。

验证（真实执行输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider`（WSL） | **2052 passed**，71.15s | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_ide_design_api_mysql.py -q -m storage_docker -p no:cacheprovider`（WSL） | **24 passed**，94.83s（含新增 revision 历史 keyset/游标绑定与 fail-closed 2 项） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **53 files / 476 tests passed**，29.79s；含新增 `pages/DesignFilesPage.test.tsx` 6 项、`pages/DesignRevisionsPage.test.tsx` 7 项、`api/ideDesigns.test.ts` 扩到 13 项（新增文件读/写/整草稿回写 3 项）、`pages/ProjectDetailPage.test.tsx` | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，`built in 619ms`；仅 chunk 体积告警 | 本轮终端输出 |

失败留痕：集成测试初轮 **1 failed / 21 passed** —— `list_designs` 的 `COUNT(*)` 复用含 keyset 锚点的 where，末页 count 缩小（真实缺陷，已修）；修复后 **1 failed** 为测试自身错误（head_seq 排序只翻 2 页却断言覆盖全部设计，改为翻到底再断言集合与 `(head_seq, design_id)` 降序），实现代码未为通过测试而更改。前端 `ideDesigns.test.ts` 最后一个用例初版用裸 transport 断言 reject（该层不做 ok 检查，不会 reject），改为经 `createEnterpriseClient` 验证 IDE Accept 与 ApiError 传播；`DesignsPage` 三个创建入口初版用 `<details>/<summary>`（jsdom 下 summary 点击激活不可靠），改为始终可见的 `<section aria-labelledby>`；Overview 测试初版在 head Revision 未返回时断言 `revision_id`，改为 `findByText` 等待。

本轮失败留痕：`ProjectDetailPage.test.tsx` 初版 `getByText("Tape-out candidate.")` 同时命中页头 `<p>` 与受控 `<textarea>`（`getMultipleElementsFoundError`），改为按 `selector: "p"` 断言并单独断言 textarea `.value`，页面实现未改。`DesignRevisionsPage.test.tsx` 初版 **3 failed**：① 恢复目标 revision 只存在于第二页，`fireEvent.change` 选中不存在的 option 使 select 值变空、preview 未发出（改为选第一页已有 revision）；② 详情断言用文件路径，同时命中 `Entry file` 与 `Files` 两处（改为断言只出现在详情里的 snapshot hash）；③ 同 ① 的连带失败。`DesignOverviewPage.test.tsx` 断言的旧文案「this contract has no revision list endpoint yet」在新增列表端点后已不成立，改为断言指向 Revisions 页的真实链接 href。实现代码未为通过测试而更改。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

Files 页留痕：`npm run typecheck` 初轮 **1 error** —— `DesignFilesPage.test.tsx` 的 `screen.findByLabelText(...) as HTMLTextAreaElement` 因 `as` 优先于 `await` 实际打在 `Promise` 上（TS2352），改为 `(await ...) as HTMLTextAreaElement`；页面实现未改。`api/ideDesigns.test.ts` 新增的整草稿回写用例初版只声明了 `schema`/`design_id`/`compile_order` 三个字段，与 `IdeSourceDraft` 必填字段不符（且会让「必须原样回传完整清单」的断言失去意义），改为完整草稿。Files 页与 client 新增用例一次通过（6 + 3 项），未为通过测试而更改实现代码。

### 结构画布（Canvas 接 IDE v1 structure draft）

Canvas 行为 ↔ 旧测试对应表（计划要求：每项旧行为必须有迁移后的测试去向）。本轮**未删除任何旧测试、未删除 legacy `DesignCanvas` 组件**，只是在 `UD/canvas` 加了一层分发点，所以多数旧行为的去向仍是它自身：

| 旧 Canvas 行为 | 旧测试 | 迁移后的测试去向 |
|---|---|---|
| 新服务端草稿默认落到登记的 legacy 验证包 | `WorkspaceFlow.test.tsx:87` | 保留（属源码草稿默认值，结构画布不写源码草稿）；源码侧由 `api/ideDesigns.test.ts` 的 `saveSourceDraft` 用例覆盖 |
| 冲突编辑留在本地 + 用采纳后的 CAS 版本保存 + 恢复需显式确认 | `WorkspaceFlow.test.tsx:108` | 保留（legacy 草稿）+ 新增 `DesignCanvasPage.test.tsx` “saves with the ETag the structure read returned”、“reports a stale draft”；确认式恢复已迁至 `DesignRevisionsPage.test.tsx` |
| 以服务端图为准，画布编辑与 RTL 落同一 CAS 草稿 | `WorkspaceFlow.test.tsx:167` | 保留（legacy）+ 新增 “draws the saved structure …”、“keeps the server-recorded block configuration …”（结构草稿已独立存储，不再与 RTL 同 CAS） |
| 显式导入本地 diagram，CAS 冲突时不改 RTL 与其它草稿输入 | `WorkspaceFlow.test.tsx:517` | 保留（legacy）+ 新增 “discloses the dropped server configuration before an import replaces the canvas”、“discards a staged import …”（导入只改本地画布，确认前零写请求） |
| diagram JSON 只作为 diagram 导入，保存时随未改动的服务端草稿输入回写 | `WorkspaceFlow.test.tsx:559` | 保留（legacy）+ 新增 “rejects a JSON file that is not a canvas diagram” |
| `?task=` / `?plan=` 直达验证上下文 | `WorkspaceFlow.test.tsx:450/473/511` | 保留在 `CanvasRoute`（legacy 分支仍接收 `requestedTask/requestedPlan`）；结构画布不承载验证上下文 |
| 布局外壳：页签激活、query 参数保留、键盘导航 | `components/design/DesignWorkspace.test.tsx`（3 项，挂载点即 `/designs/:id/canvas`） | 保留，未改动 |
| 顶层 `/canvas`、`/canvas/legacy` 显示迁移说明且不加载旧页 | `App.test.tsx:71`（it.each 4 例） | 保留，未改动 |
| Canvas 入口链接与侧栏直达 | `lib/workspaceLink.test.ts:29`、`DesignOverviewPage.test.tsx:168` | 保留；Overview 的 assets 分支由「未接线」文案改为真实入口链接，并新增与 legacy 入口互斥的断言 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm run test -- --run`（`web/`） | **56 files / 535 tests passed**，32.91s | 本轮终端输出 |
| `npx vitest run src/pages/DesignCanvasPage.test.tsx` | **20 passed**（14 → 20，新增外壳 6 项：键盘折叠/调宽/复位、从存储恢复、坏存储整体忽略、存储拒绝时如实报警、无 Fullscreen API 不谎报、跟随真实 `fullscreenElement`） | 本轮终端输出 |
| `npx vitest run src/hooks/useCanvasShell.test.ts` | **4 passed**（clamp 值域、只读不写盘、改动后才持久化、写入被拒时 `remembered=false`） | 本轮终端输出 |
| `npx vitest run src/lib/blockdiagram/structure.test.ts` | **29 passed** | 本轮终端输出 |
| `npx vitest run src/api/ideDesigns.test.ts` | **19 passed**（13 → 19，新增结构草稿读写 / validate / generate / generations / apply 6 项） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests`（WSL） | **All checks passed** | 本轮终端输出 |
| `python -m pytest tests -q -p no:cacheprovider`（WSL） | **3 failed, 2118 passed, 116 deselected**，889.95s | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，`built in 635ms`；仅既有 chunk 体积告警（Monaco `editor.api` 2.70 MB） | 本轮终端输出 |

pytest 的 3 例失败均为依赖真实 Docker 的集成用例（`tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts[visible|hidden]`、`tests/integration/test_fifo_simulation.py::test_host_and_docker_runs_isolate_workspaces`），报错为 `app/runtime/isolation.py:444` 的 `IsolationUnavailableError`（`EDA_REQUIRE_DOCKER` 已开、`EDA_DOCKER_IMAGE` 未配置）—— 即红线要求的 fail-closed，不是假装成功。本轮未修改任何 `app/` 代码；`BLOCKERS.md` 已记录该组用例需在 `EDA_DOCKER_IMAGE=cda-eda:6.9` 下执行。

结构画布留痕：`DesignCanvasPage.test.tsx` 初版 **12 failed** —— `getByRole("button", { name: /producer/ })` 同时命中块树按钮与连接行「producer.q → consumer.d」（按钮可访问名是「类型标签 + 名字」直接拼接，不含空格分隔），改为行尾锚定 `/producer$/`；再 **3 failed**：① `/2 blocks · 1 nets/` 命中侧栏标题与状态栏 → 收窄为 “… in this scope”；② stale 提示在 note 与 `role="alert"` 两处重复 → **改页面** 删除 save 失败回调里的 note（保留更完整的 alert）；③ 误断言 apply 与 generate 共用幂等键 —— 读 `hooks/useOperationKey.ts` 证实按 signature 复用、成功即 clear，二者必然不同 → 改为断言均为 UUID 且互不相等，并补「同一需求重试 generate 复用同一 key」用例；最后 **3 failed** 为断言写法（用 `getByText` 断「不存在」应为 `queryByText`；`/412/` 与 CapabilityNotice 的 `PRECONDITION_FAILED (412)` 撞重复；`CapabilityNotice` 展示的是 `code (status)`、不外露服务端 message）。

本轮自查修掉两个自己写下的页面缺陷（并非测试问题）：① 导入替换靠 key 重挂载编辑器，`dirty` / `status` 被抹掉导致 Save 锁死 → `StructureWorkspace` 新增 `initialDirty` / `initialStatus`，状态栏改读 `head.current.semantic`；② 页面又放了一个 `CanvasMinimap`，而 `BlockCanvas.tsx` 内部已渲染（会重叠出两个缩略图）→ 删除重复渲染与 import。

夹具与契约对齐：`DesignOverviewPage.test.tsx` / `DesignRevisionsPage.test.tsx` 的 `draft: null` 与新 DTO 冲突（`StructureDraftView.draft` 恒为 `rtl-structure@1` 文档，服务端不允许 null），改为完整空文档；typecheck 第二轮暴露 5 个新文件错误 —— `IdeSourceDraft` 已升 `schema: 4`（`files` 项改为 `size_bytes` / `file_digest` / `artifact`，新增 `compile_order` / `declared_ports` / `constraints`）、`structureView(draft: unknown)` 需显式收窄、未使用变量。实现代码未为通过测试而更改；本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

外壳留痕：`clampRailWidth` 初版用 `!Number.isFinite` 把 `±Infinity` 也退回默认，与钉到端点的期望不符——钉端保留了「尽量宽 / 尽量窄」的意图，只有 NaN 才需要退默认，故**改实现**为 `Number.isNaN`。折叠态持久化引入跨用例泄漏，`DesignCanvasPage.test.tsx` 新增 `beforeEach(() => window.localStorage.clear())`。三元 else 分支的 `</aside>` 漏闭合花括号（TS1005）。jsdom 无 `PointerEvent`，调宽只能走键盘断言；Fullscreen 用例必须在 `try/finally` 里挂 `HTMLElement.prototype.requestFullscreen` 与 `Object.defineProperty(document, "fullscreenElement", { get, configurable: true })`，否则桩会泄漏给后续用例。另：本轮先把「外壳未实现」写进边界（当时确实为真），随后实现并回改措辞；`scratch/scan-cjk.mjs` 扫本轮改动文件，14 处生僻字均为正常用词（用户手势 / 抹掉 / 无障碍 / 披露 / 老浏览器 / 臃肿…），无单字污染。

### 七页面 Layout（DesignShell + Tasks / Runs / Reports）

旧 `?tab=` 行为 ↔ 迁移后的测试去向（计划要求：每项旧行为必须有去向，不得以旧组件名消失为理由删覆盖）。本轮**未删除任何旧测试用例**，只把一条深链断言改指向新页：

| 旧行为 | 旧测试 | 迁移后的去向 |
|---|---|---|
| Verification tab：建任务（带 `Idempotency-Key`）、追加计划（归一化相同则复用）、ETag 冲突保留本地 | `WorkspaceFlow.test.tsx:353`（保留，未改） | 新增 `DesignTasksPage.test.tsx`：“creates a task with an idempotency key and then shows it in the list”、“appends plan versions and reuses an identical normalized plan on the task page”、“keeps local task edits when the server task version already changed” |
| viewer 只读：计划可读、不给提交入口、零写请求 | `WorkspaceFlow.test.tsx:446`（保留，未改） | 新增 “keeps plans readable for a viewer without issuing a single write”（同时钉住 `?plan=` 深链选中的 Plan 版本） |
| `?task=` / `?plan=` 直达验证上下文 | `WorkspaceFlow.test.tsx:450/473/511` | legacy 分支保留；`WorkspaceFlow.test.tsx:511` 的断言改为新地址 `UD/designs/:id/tasks/:taskId?plan=`（ReportView / VerifyPanel 的新深链同址），标题断言改为 `"FIFO regression"` |
| Runs / Reports 列表与发布过滤 | `WorkspaceFlow.test.tsx:210/289/313/329/344`（保留，`UD/runs`、`UD/reports` 仍是全局权威入口） | 新增 `DesignRunsPage.test.tsx` 5 项（设计过滤、窗口披露、空窗口不说成从未跑过、失败读取不落空态、只看已发布 manifest） |
| Revisions tab 的 `/restore-commit` 确认式恢复 | `WorkspaceFlow.test.tsx:108` | 保留在 legacy 页，**不做 redirect**（理由见上方边界）；新 Revisions 页的 `restore-preview` 链路由 `DesignRevisionsPage.test.tsx` 覆盖 |
| 布局外壳页签行为（激活、query 保留、键盘导航） | `components/design/DesignWorkspace.test.tsx`（3 项） | 保留；新的 `DesignShell` 导航另由 `DesignShell.test.tsx` 5 项覆盖（七条 href、唯一 `aria-current`、designId 转义、键盘焦点顺序、header 只一份） |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **59 files / 553 tests passed**，36.68s（56/535 → 59/553） | 本轮终端输出 |
| `npx vitest run src/components/design/DesignShell.test.tsx src/pages/DesignTasksPage.test.tsx src/pages/DesignRunsPage.test.tsx` | **18 passed**（5 + 8 + 5） | 本轮终端输出 |
| `npx vitest run src/pages/WorkspaceFlow.test.tsx` | **23 passed**（旧四 tab 行为全部保留 + 深链迁移断言） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，844 modules transformed、`built in 606ms`；仅既有 chunk 体积告警 | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 本轮只改 `web/` 与文档，`app/`、`tests/` 下无任何文件变动；上一轮记录见《结构画布》小节（ruff All checks passed；pytest 3 failed, 2118 passed） | — |

七页面留痕：`?tab=` redirect 初版写完即 **WorkspaceFlow.test.tsx 5 failed**（点 tab 后被导航走，`Restore revision ID` / `Verification task` 找不到、`Regression context` 重复、href 断言不符）—— 定位为链路不同而非用例过时，**回退 redirect** 并保留旧测试原样。`DesignTasksPage.test.tsx` 初版 **1 failed**：点「Create plan version」时资源输入框尚未渲染 —— profile 列表是独立的一次 `useAbortableLoad`，必须先 `findByLabelText("CPUs")` 再改配置；第二版仍偶发 1 failed：提交后同步断言 `Current Plan v2: …`，而选中项要等 `plans.refresh()` 回读才能命中，改为 `findByText` 等待（与全量一起跑时才暴露，属测试自身时序，页面未改）。`DesignRunsPage.test.tsx` 初版 **2 failed**：`All Runs` 在顶栏动作与窗口说明里各一个（改 `getAllByRole` 逐个断言 href）、把路由地址当成 API 前缀来比 href（新增 `pagePath` 与 `designPath` 分开）。`WindowNote` 初版用 `<Link to="../../runs">`，在 `/designs/:id/runs` 下被解析成 `/designs/runs`，改为绝对 `${root}/runs` 并补 `root` 参数。typecheck 初轮 **2 errors**：`PageProps.canManage?: boolean` 传给必填 props（在四个 Route 包装里加 `= false` 默认）与测试内 `SpaceRefV3` 误从 `api/workspace` 导入、计划 body 用 `Record<string, unknown>` 使 `message` 为 unknown（改导 `VerificationPlanCreateRequest`）。实现代码未为通过测试而更改。另：`scratch/scan-cjk.mjs` 补了两个缺陷——git 对未跟踪目录只报目录名导致新目录没被扫到（改为展开），以及全分支未跟踪时排除法失效（改为支持命令行指定本轮文件）；扫本轮 14 个改动/新增文件仅余 4 个早已核对过的正常用词，无单字污染。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### Revision 并排 Diff（Monaco Diff Editor）

计划第 259 行的「Monaco Diff」与第 208 行「DiffView 行为映射到 Monaco Diff」由此落地。关键取向：服务端的 `GET D/revisions/{base}/diff/{compare}` **不返回全文**（`app/design/asset_diff.py` 的 `MAX_FILE_DIFF_BYTES` / `MAX_TOTAL_DIFF_BYTES` 预算截断，只给 hunks 与文件元数据），所以并排视图不能从 diff 响应拼一个假全文，必须另读 `GET D/files/{path}?revision_id=` 两侧的真实正文；旧 `<pre>{hunks.join("")}</pre>` 保留为无需额外读取的证据，只是改为着色行。行为去向：

| 旧行为 | 旧覆盖 | 现在的去向 |
|---|---|---|
| 对比两个 Revision 后直接看到服务端 hunks | `DesignRevisionsPage.test.tsx` “compares two chosen revisions …”（保留，未改） | 仍然直接可见；新增用例断 `@@ -1 +1 @@` 在页面上渲染出来 |
| 无任何并排 diff 能力 | — | 新增 `RevisionFileDiff` 7 项（两侧正文按 diff 响应的 before/after 读取、added 只读一侧、403 不落空对比、binary 零请求不假装、预算截断披露、metadata-only、hunks 着色不改正文）+ 页面接线 1 项 |
| Monaco 只用于 RTL 编辑与只读查看（`CodeEditor`） | 无单测（jsdom 不实例化） | 新增 `CodeDiff` 与 `CodeEditor` 同一降级策略；**并排渲染本身仍无自动覆盖**，归入 P2 集成证据 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **60 files / 561 tests passed**，36.20s（59/553 → 60/561） | 本轮终端输出 |
| `npx vitest run src/components/design/RevisionFileDiff.test.tsx src/pages/DesignRevisionsPage.test.tsx` | **2 files / 15 passed**（新增 7 项 + `DesignRevisionsPage.test.tsx` 由 7 → 8） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，846 modules transformed、`built in 787ms`；`CodeDiff` 单独分包 `2.24 kB`（gzip 1.03 kB），Monaco 依旧不污染主包（`main` 534.71 kB）；仅既有 chunk 体积告警 | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《结构画布》小节 | — |

并排 Diff 留痕：`SourceChangeView` 初版直接引用页面里的 `items`（模块级组件拿不到该变量），编译不通过——改为页面在调用处传 `labelOf`，取不到 seq 就原样显示 revision id，不猜一个序号上去。测试初版 **2 failed**：① 403 用例把对比侧写成 `throw new Error("Unexpected request")`，`Promise.all` 先拒到这个普通 Error，页面渲染的是本地异常文案而不是权限文案——改对比侧正常返回（两侧请求仍都发出），并断 `CapabilityNotice` 的 403 文案；② `HunkLines` 断言里每个 hunk 尾部换行会多出一个空 span——属实现噪声，**改实现**（显示层去掉尾部空行）而不是放宽断言。`getByText("sha256:1…")` 命中不到：`Checksums A → B` 的可访问文本是所有直接文本子节点拼接后的整串，改用整段正则。CJK 自查：`scratch/scan-cjk.mjs` 扫本轮 6 个文件只余 `销毁`（CodeDiff 注释里的正常用词）与 `styles.css` 中早已存在的 `老`，无单字污染；但本轮仍两次写坏中文（「视觉」→「井观/井渲染」、「跟随」→「跟」），均在回读 diff 时改回——中文措辞必须逐字核对而不是只删改一次。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### dirty 守卫（未保存改动的离开确认）

计划第 202 行有前后两半。**前半「切换 scope/design 取消旧请求、清理订阅与编辑状态」此前已满足**：`WorkspaceFlow.tsx` 七个 Route 包装全部按 `designId` 打 `key`（任务详情页按 `${designId}:${taskId}`），workspace 容器按 `root` 打 `key`，重挂载即清空本地状态；所有读请求经 `useAbortableLoad`，依赖变化时 abort 上一笔。本节只补后半。

| 丢弃渠道 | 处理方式 | 用例 |
|---|---|---|
| 点 DesignShell / 面包屑 / 侧栏的站内链接离开本页 | 捕获阶段拦 `<a>`，确认后才 `navigate()` | `useUnsavedGuard.test.tsx` “blocks an in-app navigation while edits are unsaved and proceeds only after the confirmation”、“refuses to run without a data router …”（反向证据） |
| 同页只改 query / hash（`?revision_id=`、legacy `?tab=`）、跨源链接、`target` / `download` | 不拦（拦了会把用户困在同一页） | “leaves a query-only change, an outside link and a new-tab link alone” |
| FileTree 换文件、Browse 切 Revision（两者都会用服务端正文覆盖编辑框） | `guard.request()` 挂起动作，确认后才执行 | `DesignFilesPage.test.tsx` “defers switching to another file until the discard is confirmed”（并断挂起期间不多发一次文件读取） |
| 关页 / 刷新 | `beforeunload` + `preventDefault()` | “warns the browser before a reload or tab close only while edits are unsaved” |
| 浏览器前进 / 后退（POP） | **无能力拦截**，见上方边界 | — |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **61 files / 571 tests passed**，36.00s（60/561 → 61/571） | 本轮终端输出 |
| `npx vitest run src/hooks/useUnsavedGuard.test.tsx src/pages/DesignFilesPage.test.tsx src/pages/DesignCanvasPage.test.tsx` | **3 files / 36 passed**（7 + 8 + 21） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，848 modules transformed、`built in 712ms`（846 → 848 即两个新文件） | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《结构画布》小节 | — |

dirty 守卫留痕：首版按文档用 `useBlocker`，7 个用例全红，报 `useBlocker must be used within a data router.` —— 这是**实现前提错了**而不是用例过时，故改实现（改到锚点捕获层）而不是放宽断言，并把那条失败原因留作反向证据用例；该用例会让 jsdom 往 stderr 打两次原始异常，属实录，不刻意抹掉。`DesignFilesPage.test.tsx` 首版 **1 failed**：`getByText("Files")` 同时命中导航链接、页头 h1 与右侧区块标题，改用 `getByRole("heading", { level: 1, name: "Files" })` 才能真正证明「仍停在本页」。另修一处自己引入的缩进（`const [dirty, setDirty]` 被多缩成 4 空格）。`leaveMessage` 改存 ref：调用方传内联箭头时不该让 document 监听器每次渲染重挂一遍。两个页面测试各加一条目标路由（Overview / Files），否则无法区分「被拦下」与「目标页不存在」。CJK 自查：本轮 8 个文件仅余 `抹`（抹掉）、`披`（披露）、`碍`/`老`（早已核对）等正常用词，另把一处文言的 `亦` 改为 `也`。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P3：Task / Workflow / Plan / Simulator 配置（2026-12-05）

计划第 262-265 行。状态：**九张新表（`unified_14_task_workflow` + `unified_15_profiles_providers`）、`verification-workflow@1` 领域模型与 DAG 编译器、草稿/版本/校验/发布服务、Task binding、Simulator Profile 持久化管理、Plan schema 2 完整输入、Verify 预检服务、22 个 IDE v1 端点，以及前端「验证画布 / Verify 预检 / Simulator Profile 管理」三页，已实现并通过下列门禁**。P3 不新增任何真实 EDA 执行入口：画布只到「服务端重编译出 DAG → 发布不可变版本 → 预检报告」，Run 仍由既有统一链路提交。

已实现：

- 迁移与表形状：`app/persistence/workflow_schema.py` 用 `TableLayout` 声明 `platform_verification_task_bindings`、`platform_verification_workflow_drafts`、`platform_verification_workflow_draft_versions`、`platform_verification_workflow_versions`、`platform_verification_plan_bindings`（`unified_14_task_workflow`）；`app/persistence/profiles_schema.py` 声明 `platform_simulator_profiles`、`platform_simulator_profile_versions`、`platform_eda_provider_versions`、`platform_eda_provider_probes`（`unified_15_profiles_providers`）。两拨都进 `CHECKPOINTED` 台账，因此《P1》记录的逐语句 DDL 崩溃注入、幂等重入、形状漂移 fail-closed 自动覆盖它们；Task/Plan 主体表保持历史裸 DDL，未改旧表旧列。
- 领域模型 `verification-workflow@1`（`app/verification/workflow_models.py`）：15 种节点（analysis / lint / simulation / formal / coverage / mutation / synthesis / netlist / schematic / demo_backend / ppa / openroad / agent_debug / rtl_patch / reverification），每种由 `NODE_SPECS` 固定端口名与类型、必需输入、`config_model`、`verdict_source`（只有它能挂 `on_failure`）、`requires_simulation_evidence`、`requires_approval`；`MAX_NODES=64`、`MAX_EDGES=512`、图正文 ≤512 KiB、单节点 config ≤8 KiB、修复世代 ≤3；`compile()` 产出拓扑序 DAG 与 `dag_checksum`（`COMPILER_VERSION=1`）。
- 图校验 14 个诊断码：结构类 `node_config_invalid`、`data_edge_duplicate`、`data_edge_unknown_node`、`data_edge_unknown_port`、`data_edge_type_mismatch`、`data_edge_multi_driver`、`required_input_missing`、`control_edge_duplicate`、`control_edge_unknown_node`、`control_trigger_unsupported`、`graph_cycle`；红线类 `simulation_evidence_required`（图里没有 simulation 节点即阻塞——形式/覆盖率/后端结论不得顶替真实 `results.xml`）、`repair_budget_exceeded`；`orchestration_only` 为 warning。`validate` 把**结构错误**与**环境未就绪**分栏（`WorkflowValidationReport.valid` 只由结构错误决定；执行链没接通不等于用户的图画错了），环境判定来自装配根注入的 `readiness`，服务自己不探测工具。
- 草稿 / 版本 / 编辑历史：草稿 head 与逐版本历史分表，`version` + `checksum` 是 CAS 前置；发布只接受服务端当前 head 并由服务端重编译，客户端传不进第二张图；`platform_verification_workflow_versions` 是 append-only 死行（graph_json / dag_json / 两个 checksum / compiler_version / message）。
- Task binding：`GET/PUT T/binding` 整体替换四个指针（revision / plan_version / workflow_version / simulator_profile），`binding_version` 自增、正文摘要进 `checksum`；空 binding 也有合法 ETag（服务端同源算摘要，不需要额外初始化端点）；跨 Task 拿别人的 workflow_version 一律 404。
- Simulator Profile（`profile_models.py` / `profile_store.py` / `profile_service.py`）：spec 只有 `catalogue_profile_id`、`hdl_standard`、`trace_format`、`coverage`、`stages`、`resources`，`extra="forbid"` 让 argv / 镜像 / 宿主路径这类键直接 422；仿真器标识、experimental、本地可执行性一律由批准目录反查（`app/tools/eda/profiles.py`：verilator、icarus + questa/vcs/xcelium 三个 experimental），本机可执行性由 `app/tools/eda/simulators.py::host_simulators` 的白名单 `which` 级探测给出，探测本身失败 = `unknown`，绝不回落成「假设已装」。诊断：`provider_required`、`local_execution_unavailable`、`coverage_unsupported`（能力越界即 `UNSUPPORTED`，不静默关掉覆盖率）、`resources_clamped`、`trace_enabled`、`simulator_not_installed`。版本 append-only + head/default 指针 + 逐版本启停。
- Plan 完整输入（`plan_models.py`，`verification-plan-input@2`）：schema 1 的 Plan 正文一字未动（加字段会改变已有行摘要、历史 Run 立刻读不出来），完整输入落 `platform_verification_plan_bindings.spec_json`，`UNIQUE(plan_version_id)` 保证「一个 Plan 版本一份输入」；验证资产用「逻辑路径 + 期望 checksum + 字节数」引用 Revision 里的文件而不复制正文，testbench / reference_model / assertions 三角色单独出一个摘要——这就是红线 4「测试文件 checksum 变化即失败」的比对基准；资源 clamp 只在 `accept_clamp` 为真时允许。
- Verify 预检（`preflight_service.py` + `POST D/verification-previews`）：展开固定输入、逐阶段能力/许可证就绪、批准资源与 clamp 差异、不可执行原因；本模块不 import 任何 Run 创建入口、不写表，序列化里 `created_run` 恒为 `False`（写死，不是可翻转字段）。
- API（22 个 IDE v1 端点，统一 `ide-v1` 强 ETag + `Vary: Accept` + `Cache-Control: no-store`）：`ide_workflows.py` 11 个（draft 读/写、validate、发布、版本列表/单读、capabilities、binding 读/写、full-input 读/写）、`ide_profiles.py` 10 个（列表、目录、preview、创建、详情、patch、版本列表、加版本、版本启停、validate）、`ide_previews.py` 1 个。写入口缺 `If-Match` → 428，不匹配 → 412；创建与登记类走 `Idempotency-Key` 回执（同键同正文 → 200 `created:false`，不产生第二行）；相同正文加版本由服务端去重；三个服务在 `app/api/v3/app.py` 装配。
- 前端：`api/ideVerification.ts`（`bindIdeVerification(ide.request, scope)` 复用 IDE 已配好会话/CSRF/401/错误体解析的传输层，22 个方法：7 工作流 + 2 binding + 2 full-input + 10 profile + 1 预检；18 条用例盯的是 CAS 标签、Accept、幂等键与错误传播，验证侧不写第二套认证）、`lib/workflow/model.ts`（画布纯函数：增删/移动/重命名节点、连数据与控制边、改 trigger、撤销栈、与服务端同口径的 64/512 clamp）、`components/workflow/WorkflowSurface.tsx`（节点种类与端口只渲染服务端 `capabilities` 返回的内容，前端不自造节点）、`lib/verification/preflight.ts`（资产映射 / 配方映射 / pin 草稿 / 资源行 / Revision 摘要五个纯函数）、`pages/DesignWorkflowPage.tsx`（草稿编辑 + 校验分栏 + 发布 + 版本只读回放 + 运行态叠层 + binding 表单）、`pages/DesignVerifyPage.tsx`（预检报告 + 固定输入登记与幂等反馈）、`components/enterprise/SimulatorProfileManager.tsx` + `pages/SimulatorProfilesPage.tsx`（`/settings/profiles`，与既有 Workflow Profiles / Registered Tools 三个区块并列，不改名不合并）；`WorkspaceFlow.tsx` 新增 `UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 两条路由并在任务面板挂入口。

自动化验收逐条（计划第 264 行）：

| 要求 | 落点 |
|---|---|
| 两画布状态隔离 | `test_workflow_canvas_mysql.py::test_structure_canvas_and_verification_canvas_never_overwrite_each_other`（三条 head 行 + 历史行数原始比对） |
| 图类型 / 环 / 失败条件 / 配置校验 | `tests/unit/test_verification_workflow_models.py`（16 项，逐个诊断码）+ `DesignWorkflowPage.test.tsx` 的本地预检拒绝用例 |
| Plan 冻结 | `test_plan_full_input_pin_is_append_only_per_plan_version`（改内容 → 409，只能新版本）+ `test_verification_plan_models.py`（25 项） |
| Profile 版本 / 禁用 | `test_simulator_profiles.py`（32 项）+ `test_relogin_restores_every_configuration_and_cas_tags`（第二版本与 head 指针读回） |
| scope 约束 | `test_ide_workflow_api_v3.py`（20 项）+ `test_tasks_under_one_design_keep_independent_workflow_state`（跨 Task 指针 404） |
| 资源 clamp | `test_simulator_profiles.py` 的 `resources_clamped` + `preflight_service` 的「未接受 clamp 即阻塞」 |
| 幂等重复点击 | `test_published_versions_are_immune_to_later_draft_writes`（同 head 重放 → 200 `created:false` 且行数不变）+ full-input 换键同正文 + 前端 `useOperationKey` 复用 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider`（WSL） | **2204 passed**，90.34s（P2 基线 2052 → +152，全部来自 P3 八个文件） | `out/gate-unit-p3.txt` |
| 逐文件单测 | workflow_models 16 / plan_models 25 / simulator_profiles 32 / preflight 25 / ide_workflow_api 20 / ide_profiles_api 23 / ide_previews_api 7 / schema_columns 4 | `scratch/p3_unit_counts.sh` |
| `CDA_STORAGE_IT=1 pytest <五片> -m storage_docker -q`（WSL，分片脚本） | b1 **21 passed** 125.59s、b2 **34 passed** 67.59s、b3 32 passed + 1 INFRA 失败、b4 **26 passed** 27.52s、b5 **29 passed** 130.23s（合计 143 条） | `scratch/p3_it_shards.out` |
| b3 失败文件单跑 | `test_ide_migration_preview_mysql.py` **1 passed** 16.19s —— 判定为容器争用而非产品回归 | `out/it-b3-rerun.txt` |
| `pytest tests/integration/test_workflow_canvas_mysql.py -m storage_docker` | **6 passed** 65.14s（真 MySQL + MinIO + 真会话 HTTP 层） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | `out/guard-alone.txt` |
| `npm run typecheck` / `npm test -- --run` / `npm run build`（`web/`） | 通过（无错误输出） / **68 files · 686 tests passed** 41.83s / 成功 `built in 767ms`（新增 7 个测试文件 · 114 条用例：client 18、画布 15、profile 管理 12、preflight 22、model 23、workflow 页 14、verify 页 10；仅既有 chunk 体积告警） | 本轮终端输出 |

发现的真实缺陷（改的是产品代码，不是断言）：

- **`platform_verification_task_bindings` 没有 `scope_json` 列，而 `workflow_store` 的两处 SELECT 都带着它**（普通读 + `FOR UPDATE` 读）。真库上任何一次 Task binding 读写必然 503 `STORAGE_BACKEND_ERROR (1054, "Unknown column 'scope_json' in 'field list'")`；单元层全部桩数据，看不见这类错——是 P3 集成第一次真正读回 binding 才暴露的。修法：新增 `_require_scope()` 只复核 `scope_key` 与可执行作用域（作用域真相在 Task 行的 `scope_json`，由 `lock_task` 校验），两条 SELECT 去掉该列；**没有改 schema 去迁就代码**。
- 为这一类「手写 SQL 列名与迁移声明形状不一致」补了不依赖 mysql 的纯文本门禁 `tests/unit/test_verification_schema_columns.py`（SELECT 列表 / INSERT 列与占位符数 / UPDATE 的 SET 目标 ⊆ 迁移 `TableLayout` 声明列），并留一条负例把真实踩到的 `,scope_json` 塞回去断言门禁恰好报出一条违规——证明它敏感，不是恒绿。

边界（不得当作已完成能力）：

- 两条新路由的 URL 直达未在 `WorkspaceFlow.test.tsx` 增加用例（页面测试自带 `MemoryRouter` 命中真实路径，但「从任务面板点进去」这条链路只到入口按钮）。
- 画布的运行态叠层只读一次真实 Run 的阶段状态并统计「有节点却没跑到」的阶段，P3 不触发执行；`claim/lease/fence/typed receipts` 属 `unified_16`（P4）。
- 批准目录里只有 verilator、icarus 两个本地可执行配方，questa / vcs / xcelium 恒判 `local_execution_unavailable`（error）；预检对商业许可证不做推断，没探测就是 `unknown`。这三者的真实执行门禁按计划在 P4 现场验证，缺失即 BLOCKED，不在 P3 用假数据补。
- 历史 Plan（schema 1）没有完整输入登记，`GET …/full-input` 返回 404 是预期，前端如实显示「未登记」而不是当作校验通过。
- 列名门禁只盯 SELECT 列表、INSERT 列/占位符、UPDATE 的 SET 目标；`WHERE` 里的列名、多表 JOIN 的裸列、以及历史裸 DDL 表不在覆盖内（由 `tests/integration/*_mysql.py` 用真库盯）。动态占位符只静态展开 `{sep.join('%s' for _ in range(N))}` 一种写法，展开不了的字段跳过计数。
- 全量 `tests/integration -m storage_docker` 在同一进程里串行建/拆 21 个隔离 MySQL 容器会把 60 秒就绪窗口压穿（本轮首跑 24 个 `INFRA_FAULT` + 2 个连带失败；分五片后除一次超时外全绿，超时的文件单跑通过）。这是本机基础设施边界：**不得当作产品通过，也没有放宽就绪窗口**。分片脚本留在 `scratch/p3_it_shards.sh`。该边界本应单独立为 `BLOCKERS.md` 的 BLOCKER-015，但那个文件处于 IDE 待审改动状态、本轮无法编辑（写入被工具拒绝），所以只在此处与下方留痕完整记录现象/定界/绕行与解除条件。
- `unified_14/15` 只落表与服务，未接生产库；所有数据库测试仍用一次性 MySQL/MinIO，不读取用户存储环境文件。

留痕：`test_workflow_canvas_mysql.py` 初轮 **6 failed** 全因夹具签名误用（`base(scope, design)` 要带 `.design_id` 的对象，我传了字符串 id → `AttributeError`），改为本地 `design_root()` 后 4 passed；再 2 failed：① Task binding 读回 503（即上面那条真实缺陷）；② profile 第二版把 `trace_format` 改成 `fst` → 503 `UNSUPPORTED`，verilator 目录只声明 vcd，**这是产品 fail-closed 正确、我的正文非法**，改为只动 `resources.memory_mib` 与 `notes`。relogin 用例初版把「旧标签 PUT 应 412」写在了没人推进 head 的位置上（标签当时确实还有效，返回 200 是对的），改为另一会话先存一版再让旧标签撞 412——这才是 CAS 语义。新门禁自身三轮修补：无界常量展开 → RecursionError（改有界 4 轮）；JOIN 两表时把版本表的列当成 head 表的（改解析 FROM 别名，多表只校验限定列）；`range(11)` 动态占位符数错判成「列数 11 与占位符 1 不一致」（改为连花括号静态展开，展开不了只跳过计数，并补 `probe(11)` / `probe(10)` 两条正反用例）。另：把 `scripts/` 一起交给 ruff 会命中 12 条历史 E402（`import` 不在文件顶部），不属本轮改动、未动，门禁口径仍是 `ruff check app tests`。另：`BLOCKERS.md` 本轮写不进去（IDE 报「无法确认旧会话中待审改动的来源」），按工具要求停编辑而不是绕过（不终端覆写、不改名），容器争用那条基础设施边界因此只记在上方边界与留痕里，解除前不得把它当作已完成记录。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P4：完整执行链路、Provider 与真实 EDA 证据（2026-12-06）

计划第 267-270 行。状态：**`unified_16_run_input_pins` 与 `unified_16b_remote_executions` 两拨追加迁移、Run 写入口冻结完整输入、已发布画布 DAG 编译为可调度阶段图（批准目录闸 + 原生证据 parser）、Remote EDA Provider 的登记/探测/批准/恢复四事实落库、typed receipts 与租约围栏的 SQL 语义、10 个新 IDE v1 端点，以及 Verilator+Cocotb / Lint / 覆盖率 / 变异四类真实执行证据已经拿到**。Formal / Synthesis / Netlist / OpenROAD / 商业仿真五类门禁按本机探测结论判 **BLOCKED** —— 既不是通过，也不是失败。P4 不接生产库、不接商业许可证、不联网取工具。

已实现：

- 迁移与表形状：`app/persistence/input_pin_schema.py` 增 `unified_16_run_input_pins`（表 `platform_run_input_pins`：Revision 快照、受管工作流版本、Simulator Profile 版本、Provider 摘要、测试资源与配方摘要、`expected_tests`、`checksum`、`reason_json` 缺项码）；`app/persistence/execution_schema.py` 增 `unified_16b_remote_executions`（`platform_remote_executions` / `platform_execution_receipts` / `platform_execution_leases`）。两条都进 `CHECKPOINTED` 台账，因此《P1》记录的逐语句 DDL 崩溃注入、幂等重入、形状漂移 fail-closed 自动覆盖它们。执行侧唯一约束写死在库里：`UNIQUE(attempt_id)`（超时后必须先 reconcile 同一条记录，不许因为「没收到回复」就再建一个作业）、`UNIQUE(provider_version_id, remote_job_id)`（两个 attempt 共用一个远程作业会让证据归属变成猜测）；回执只存摘要与脱敏正文，凭据、原始 header、任意远程 artifact URL 一律不落库。
- Run 完整输入（`app/workflow/unified/input_pin.py` + `input_pin_store.py`）：`pin_managed_run` 在 Run 创建事务内冻结投影，权威行仍在各自表里（只冻结、不复制真相，读回时与登记摘要逐字比对，不符即 `ArtifactIntegrityError`）。未绑定 Task/Plan 的入口（旧 Job 兼容口、回归派发）也必须留下 pin 行，`source='unbound'` 且 Plan 侧字段全空，缺哪些维度用机器码 `reasons` 写死，允许的码由 `UNBOUND_REASONS` 白名单固定；`missing_dimensions()` 只报事实、不构成通过判定。统一执行侧提交前按 Run 的冻结输入把阶段图算回来，装配缺失直接 `ConfigurationError`，不静默退回服务端写死的模板。
- 画布 DAG → 可调度阶段图（`app/workflow/unified/published.py::compile_published_workflow`）：同一发布版本 + 同一冻结输入永远编译出同一阶段图，`plan_sha256` 让发布器能复验存储的阶段没被改写。三道闸写死在编译期：`RUNNER_RECIPES`（本构建真正带容器 runner 的阶段才进得来）、`PARSER_BY_STAGE`（每个阶段必须点名一个真实存在的原生 parser：`verilator-lint-report` / `cocotb-results-xml` / `sby-native-status` / `yosys-synthesis-report` / `netlistsvg-render`）、`DESIGN_SCOPED_PARSERS`（`sby-native-status` 只对 `fifo` 成立，换个 top 编译时就拒，不等运行时）；编排节点（analysis / agent_debug / rtl_patch / reverification）本轮统一执行器未接通 → 明确拒绝，不静默丢弃后声称等价。客户端写在节点里的 argv / 镜像 / 路径一律不参与。
- Provider（`provider_models.py` / `provider_store.py` / `provider_service.py`）：登记、探测、许可、仿真四件事用类型固化成互不越界的四层事实 —— `ProbeFindings` 的 `reachable` / `protocol_ok` / `auth_ok` / `tools` 逐层依赖（「连不上却报告已认证」在构造期就 `ValidationError`），能力只能来自 discovery 回填 + 管理员批准（`vendor` 只是候选品牌，必须被 `observed_vendor` 印证）；`ran_simulation` 被钉死为 `False`，协议层能给出的最好结论只是「拿到了可解析的原生报告」；`endpoint` 必须等于一条已批准网关端点的目标 URI，SSRF 判定仍在 `ProtocolGateway` 单点做；`secret_ref` 只是 `CDA_SECRET_*` 引用，从不接受也不回显凭据物料。版本行与探测行只追加/终态化，迟到结果不得覆写已终结探测；`running` 行在读取时回收成 `lost`。
- typed receipts 与执行身份（`app/verification/execution_models.py` / `execution_store.py` / `execution_service.py`）：`ExecutionReceipt` 是判别联合而不是塞满可空字段的大字典 —— `LocalContainerReceipt` 必须带真实容器身份（`container_execution_id` / `image_id` / `command_key` / `trace_sha256`，只能来自已落库的容器台账），`RemoteProviderReceipt` 必须带 provider 版本 + `remote_job_id` + `input_digest`，两类在构造期就无法互相冒充。终态不可回退（`succeeded` / `failed` / `cancelled` / `lost`），迟到结果只能作为新回执追加；`uncertain` 是一等状态：提交超时既不算失败也不算成功，必须先按幂等键回查，回查无定论就一直留在 `uncertain`。本域**没有 PASS**，执行结论仍只来自 `results_xml` 解析。
- API（10 个新 IDE v1 端点）：`app/api/v3/ide_providers.py` 9 个（列表 / 详情 / 版本列表 / 登记 201 / `connection-tests` **202 + 轮询列表 + 单读** / approve / 启停）+ `app/api/v3/unified_runs.py` 的 `GET …/runs/{id}/input-pin`。`connection-tests` 强制 `Idempotency-Key`（探测行主键是 uuid，没幂等键时客户端重试就是两次真实网络往返）；202 只表示「探测已受理」，绝不表示连通；`facts.simulation_passed` 在类型层面恒为 `false`。provider 的数据作用域在项目、鉴权按工作区判（更深的门），反过来做会让同一端点在每个工作区变成一个新身份。
- 商业与远程降级（`app/tools/eda/commercial.py` / `remote_adapter.py` / `mcp_backend.py`）：VCS / Xcelium / Questa 目录在位但本机探测恒 `NOT_INSTALLED`；`RemoteEDAAdapter` 七方法（discover/submit/query/cancel/logs/collect/recover）全部只经 `ProtocolGateway`，网络之外不做任何判定；`McpBridgeAdapter` 的结论必须带 `transport` 指纹（`scripted` 回放的 `capability_digest` 与 `http` 现场是两个值，归档不能拿回放冒充现场）。
- 验证资产（`examples/fifo/verification_packages/enhanced_v1/`）：八条已登记变异变换 + 四套 suite（可见 / 隐藏 × 基础 / 增强）。为让 golden 与变体真能进仿真，本窗口在 `rtl/fifo.sv` 做了**一处**抑制（见下方「红线 8 说明」），已登记的八条变换片段逐字节未动。

真实执行证据（本轮实测，数字只来自工具产生的报告文件）：

| 环节 | 真实结果 |
|---|---|
| 内置 FIFO Golden | `make verify` 的 fifo-verify：`rtl/fifo.sv`、seed `20261112`、visible `fifo_test` **7 tests / 0 failures / 0 skipped**、exit 0、`verdict=PASS`，`results.xml sha256:5419abf4bca628b4c48bcde31fd3beb0924b0c31cdaaee9aceb98589e4054d9d`，`cocotb.log` 同批归档，真实 `make` 执行 25.914s |
| 用户导入多文件 RTL + 独立测试包 | 3 文件（entry `rtl/fifo.sv` + `rtl/fifo_array.sv` + `rtl/fifo_defs.svh`），bundle digest `sha256:27ac66a9…`；**7/0/0、exit 0、verdict=PASS**，`results.xml sha256:8f10f16792e48dfe69a35e38644481bbe60fd90e0cfd8856b4572ccc4919ee88` |
| 反向对照（缺陷必须真失败） | 往同一导入 bundle 注入缺陷 → 该链路判 **FAILED**（`test_injected_defect_in_the_imported_bundle_fails_for_real`），证明 PASS 不是因为判定恒绿 |
| Lint | Verilator 5.050 `--lint-only -Wall -Wno-fatal` 跑三文件 bundle：exit 0、**errors 0 / warnings 0**、combined 输出 300 bytes、报告正文 313 bytes 首行 `exit_code=0`、调用 trace 两次 `['verilator.version','verilator.bundle_lint']`；示例 RTL（fifo / counter / async_fifo）同样 0/0 |
| Lint 反向对照 | 故意写坏的 `scratch/p4-lint-probe/unclean.sv` → **warnings=2**（`%Warning-WIDTHTRUNC …:9:14`、`%Warning-UNUSEDSIGNAL …:4:25`），证明计数来自工具输出而非硬编码 0 |
| 覆盖率 | 真实 `coverage.dat` 经 `verilator_coverage` 导出：总 **line 6/6、toggle 374/374**；逐文件 `fifo.sv` line 0/0 · toggle 44/44、`fifo_array.sv` line 4/4 · toggle 330/330、`fifo_defs.svh` line 2/2 · toggle 0/0（workspace `run-20261206T045917Z-e5b4d234351b4ae4ae89896c1b7b4a7b`） |
| 变异（enhanced-v1 八候选，真实 Verilator+Cocotb） | 公开报告 `p4mut-fifo/fifo_v2_mutation/v0001/mutation_report.json`：**`quality_status=evaluated`、`total 8`、`readable 8`、`killed 8`、`score 100.0`**；控制阶段 `status=PASSED`、`expected_suites 4 = completed_suites 4`、用例 6/7/3/3 且 failures 0；`bundle_digest sha256:4f90a75d…`、`specification_digest sha256:8eb94a67…`、`verification_digest sha256:c26cd2ab…`、`environment_digest sha256:fc28d52a…`、`plan_digest sha256:81fa5717…`；policy 是 `report-only`（`minimum_score=null`），`quality_passed` 如实为 `null`，不拿分数冒充门禁 |

八条候选的逐套件真实失败数（`failures/tests`，全部 KILLED，私有归档 `scratch/p4-mutation-store/private-mutation-0d980f2ac6a0428986c538fb03b1c28d`）：

| 候选 | `fifo_enhanced_test` | `fifo_test` | `fifo_enhanced_hidden_test` | `fifo_hidden_test` |
|---|---|---|---|---|
| m01 | 2/6 | 3/7 | 3/3 | 2/3 |
| m02 | 5/6 | 6/7 | 3/3 | 3/3 |
| m03 | 5/6 | 4/7 | 3/3 | 3/3 |
| m04 | 6/6 | 7/7 | 3/3 | 3/3 |
| m05 | 4/6 | 5/7 | 3/3 | 3/3 |
| m06 | 5/6 | 4/7 | 3/3 | 3/3 |
| m07 | 6/6 | 6/7 | 3/3 | 3/3 |
| m08 | 1/6 | 2/7 | 3/3 | 2/3 |

自动化验收逐条（计划第 269-270 行）：

| 要求 | 落点 |
|---|---|
| claim / lease / fence | `test_execution_service.py::test_takeover_bumps_fence_and_blocks_the_stale_worker`、`test_submit_refuses_stale_fence_before_any_write` + `test_eda_executions_mysql.py`（真库上租约接管把 fence 加一，旧持有者的 `advance` / `heartbeat` / `remote_job_id` 回写全部撞墙） |
| 取消与重试故障注入 | `test_execution_service.py` 的 `test_cancel_confirmed_closes_execution` / `test_cancel_not_confirmed_leaves_state_to_query` / `test_cancel_uncertain_marks_uncertain` / `test_cancel_on_terminal_is_refused_without_calling_bridge` / `test_cancel_exception_marks_uncertain`（桥说取消才算取消，说不清就留给 query） |
| remote timeout 的 uncertain outcome | `test_submit_timeout_with_empty_reconcile_is_safe_to_retry`、`test_submit_exception_is_uncertain_and_redacted`（异常正文里的凭据物料被脱敏后才落库） |
| 迟到结果 | `test_late_collect_after_terminal_appends_only`（终态只追加回执、不改状态）、`test_eda_executions_mysql.py::test_stale_probes_are_harvested_as_lost` |
| 原生报告坏样本 | `test_results_xml.py::test_broken_xml_is_rejected`、`test_enterprise_worker_p3.py::test_missing_or_invalid_xml_never_passes_even_exit_zero`（+ 符号链接/超限 XML 拒绝）、`test_cocotb_runner.py::test_zero_exit_without_results_xml_is_rejected` |
| SSRF / 凭据 | `test_protocols_e1.py` 的 SSRF 段（默认拒绝、私网仅显式例外、回环与元数据永不放行、DNS 重绑定）、`redact_secret` 与 `SecretValue` repr 掩码；P4 侧 `test_provider_service.py` 把 `EndpointDeniedError` 归成 `ProbeFailure.DENIED`、`test_remote_adapter.py` 拒绝伪造的认证层 |
| 对象 checksum | `test_collect_verifies_inline_checksum`、`test_approve_rejects_tampered_probe_body`、`test_execution_models.py::test_execution_readback_rejects_malformed_digests`、`test_draft_assets_mysql.py::test_remote_corruption_and_missing_objects_never_fall_back_to_valid_cache` |
| 画布 → 派发 → 发布全链 | `test_unified_published_dispatch_mysql.py`（真 MySQL：画布编译出的 DAG 提交、派发、发布，与固定模板 workflow 互不覆盖） |
| 缺失环境不冒充 | `test_p4_blocked_gates.py`（9 项）+ `test_p4_real_execution.py::test_missing_frontend_tools_report_not_installed` |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `make verify`（WSL，四阶段） | **exit 0**。lint：`uv tool run --offline ruff check app tests` → `All checks passed!`（0.4s）；strict：`python3 -m pytest tests -q -W error -p no:cacheprovider` → **2585 passed / 193 deselected in 1202.28s（0:20:02）**；fifo-verify：`scripts/run_fifo_sim.py --expected-tests 7` → **7/0/0 PASS**（28.8s）；p55-gate：确定性 **67 passed** + replay 12 runs → **门禁通过**（1270.1s） | `scratch/p4_make_verify.log` |
| `CDA_MUTATION_IT=1 pytest tests/integration/test_p4_real_mutation.py -m mutation_real` | **3 passed in 1394.48s（0:23:14）**，exit 0（04:55:12Z→05:18:56Z） | `scratch/mutation_it_run2.log`、`scratch/mutation_progress.sh` |
| `pytest tests/integration/test_p4_real_execution.py` | **5 passed in 89.43s** | `scratch/p4_exec_rerun.log` |
| `pytest tests/integration/test_p4_blocked_gates.py` | **9 passed in 15.97s** | 本轮终端输出 |
| `CDA_STORAGE_IT=1 pytest <七片 24 个 *_mysql.py> -m storage_docker`（WSL） | 最终 **187 passed / 0 failed**：m1 **21 passed** 169.55s、m2 **34 passed** 66.87s、m3 **33 passed**（9 + 单文件 24 passed 122.11s）、m4 **26 passed** 33.20s、m5 **29 passed** 174.70s、m6 **16 passed** 61.37s、m7 **28 passed** 80.32s | `scratch/p4_it_shards.out`、`p4_it_m1.log`、`p4_it_m3.log`、`p4_it_m3b.log`、`p4_it_m4.log` |
| `npm run typecheck` / `npm test -- --run` / `npm run build`（`web/`） | 通过（无错误输出） / **68 files / 686 tests passed** 33.37s / 成功 `built in 654ms`（仅既有 chunk 体积告警；P4 未改前端） | `scratch/p4_fe_gates.log` |
| `uv tool run --offline ruff check app tests` | **All checks passed** | `scratch/p4_make_verify.log` 的 lint 阶段 |

发现的真实缺陷（改的是产品代码，不是断言）：

- **失败窗口判读失败会否决整次真实执行**（`app/tools/eda/cocotb_runner.py`）：enhanced-v1 战役首跑 **3 failed**，八条候选全记 `INVALID / MUTATION_INVALID`、`exit_code=None`、`results_xml=None`，被拒归档里同一句「失败窗口无法判读，原始执行证据已保留」。真相是该运行**已经有完整干净的 `results.xml`**（离线用真实 `parse_results_xml` 复读：每条候选 tests 6/3、failures 1-6，无 `<error>`、classname 正确），只是 `failure_context.json` 的正文判读不了，而 runner 在 `assess_results_xml` 之前就把整次运行抛 `SimulationResultError` 作废 —— 失败运行的定罪证据因此整体丢失。修法照 `coverage_error` 的既有先例降级：新增 `SimulationRun.failure_window_error`，原始窗口文件仍归档、窗口不附上、记 reason code 并 `logger.warning`，**结论继续由 `results.xml` 决定**；不动任何断言、不改 RTL 资产。补 2 条用例锁死（`legacy-window` 不否决、`contract-window` 照常附上）。
- **画布 DAG 顶着 profile 名字登记会撞主键**（`app/workflow/unified/published.py`）：`platform_unified_workflows` 主键是 `(workflow_id, version)` 且全局唯一，沿用 profile 当身份时，同一部署里的第二张画布会撞进同一行、被判成「已登记其他定义」——不同 Design/Task 的 Run 互相打死。改为按阶段图内容摘要命名（`<profile-slug>-dag-<digest16>`），同一张图仍可幂等重登记，固定模板继续占用 profile 本身。
- **备份清单只盯 `platform_unified_` 前缀，看不见执行证据**（`app/persistence/unified_backup.py`）：`unified_14/15/16b` 引入的 `platform_verification_*`、`platform_simulator_*`、`platform_eda_provider_*`、`platform_run_input_pins`、`platform_remote_executions/receipts/leases` 都不带该前缀，漏进清单会让恢复演练看不见 Run 的冻结输入与执行回执；改为按迁移台账取「统一执行迁移」并依声明外键定恢复顺序（legacy 的 sessions / service tokens / LLM 配置 / 网关端点仍不属执行证据面，不导出）。
- 测试侧缺陷（非产品）：`test_p4_real_mutation.py::private_archive` 的 glob 同时命中 store 自己写的 `meta.json`，把元数据当成被摘要覆盖的证据正文读；改为只匹配 `<name>/v*/<name>.json` 并在 docstring 写明理由。

红线 8 说明（改了资产必须写理由并重跑基线）：`examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv` 第 10-15 行把 `WIDTHEXPAND` 在该模块作用域内降为非致命。理由是 golden 语义一字未动（`count` 仍是 `ADDR_BITS+1` 位，与 32 位 `integer` 比较在语法上必须零扩展），而 Verilator 5.050 默认把 `WIDTHEXPAND` 当致命错误（`%Error: Exiting due to 1 warning(s)`），不改这里 golden 与八条已登记变体都进不了仿真、拿不到任何 `results.xml`；八条变换片段被 precondition 要求逐字节精确匹配，无法在变体侧改，修正点只能落本文件；静态检查阶段仍用独立的 `-Wall -Wno-fatal` 报出位宽问题（本轮 lint 证据即来自该路径）。基线重跑：`make verify` strict 阶段 **2585 passed / 193 deselected**、fifo-verify **7/0/0**、变异战役 **3 passed**，均在此抑制存在的前提下完成。

边界（不得当作已完成能力）：

- **五类门禁 BLOCKED，依据是探测而不是推断**：`docs/p4-toolchain-probe-20261205.md` 实录本机与三个 `cda-eda` 镜像都缺 `sby` / `yosys` / `openroad` / `iverilog` / `sv2v`，商业仿真器本机不存在。Formal / Synthesis / Netlist / 演示后端（PPA、OpenROAD）/ 商业仿真（VCS、Xcelium、Questa）因此全部 `NOT_INSTALLED → BLOCKED`；`test_p4_blocked_gates.py` 那 9 项证明的是「缺工具时不伪造 status / metrics / SVG / netlist」，**不证明**这些阶段可用。补齐环境后必须先重跑探测命令、把新的真实输出追加进该文档，再解除对应门禁。
- **失败窗口的 schema 分裂未收敛**（本轮只做降级，未动设计）：`app/verification/packages/drivers.py::CycleBench.check` 写 `{"schema_version":1,"cycles":[{"cycle","inputs","observed"}]}`，而 `app/tools/eda/failure_window.py::FailureRecorder` 写契约形状（`visibility` / `source` / `failure_kind` / `samples` / `failure_cycle`），两者都自称 schema 1；`CycleBench` 的 `drive()` 预沿检查与 `step()` 后沿检查天然落在同一 cycle，违反 `FailureWindow`「cycle 严格递增唯一」的不变式；全仓库没有任何旧格式消费者，唯一读者 `load_failure_window` 只会拒。结果是增强套件的失败现场被归档但判读不了（`failure_window_error` 有记录、不静默），且 `app/regression/service.py:142-147` 对增强套件仍会抛异常。收敛要么改四种设计共用的 golden 驱动、要么改契约模型，属超出 P4 的设计决策，**记为已知缺口**。
- 变异报告的 `environment_known=false`、`simulation_pass=false`、`equivalence_proven=false`、`quality_passed=null` 是报告的真实字段，不是漏填：本策略是 report-only，且变异结论不得顶替仿真 PASS（红线 9），两类证据分别归档。
- `unified_16` / `unified_16b` 只落表与服务，未接生产库；所有数据库测试仍用一次性 MySQL/MinIO，不读取用户存储环境文件；历史 Run（迁移之前创建）读回「未固定 / 未登记」，不补写。
- 远程执行的现场链路只到「适配器 + 落库 + 回执 + 恢复查询」全部真实可用，但没有真实远程 EDA 端点可连：`connection-tests` 的 202→探测→`lost`/`failed` 生命周期用可注入的桥验证，`test_p4_blocked_gates.py::test_commercial_simulators_grant_nothing_without_a_bridge` 明确无桥时不授予任何能力。
- MySQL 集成现场有**两类独立的基建前提，本轮都被踩到**（结论：不是产品缺陷，但必须按证据说明，不能靠重跑蒙过去）。① **共享存储容器必须在位**：`test_run_store_mysql.py` 一类用例连的是 `make storage-up` 起的 `cda-storage-mysql`，首轮七片跑之前该容器已是 `Exited (127)`（`docker logs` 末尾停在 "ready for connections"、无优雅关闭记录），于是 m1/m4 大面积失败（合计 42 例失败）。A/B 取证：未起存储 → `exit=69`、**2 failed**（`scratch/p4_it_before.log`）；`docker compose --env-file docker/.env.storage -f docker/storage.compose.yml up -d mysql` 20s 转 healthy 后同一片 → **2 passed in 3.62s**（`scratch/p4_it_after.log`）。conftest 用退出码 69 表达「存储不可用」而不是 skip，正是为了不假装通过。② **隔离容器就绪窗口在串行建拆时会被压穿**（沿用《P3》记录）：`tests/support/unified_mysql.py::isolated_unified_mysql` 每个模块启拆一个 `mysql:8.4`，`_wait_for_mysql` 固定 60 次 × 1s；存储起来后重跑 m3，`test_ide_design_api_mysql.py` 24 例全在 setup 报 `INFRA_FAULT：隔离 MySQL 容器在 60 秒内未就绪`，而单文件独跑同一片 → **24 passed in 122.11s**，同时实测空闲机上手起同一个镜像到可连接只要 **8s**（`scratch/p4_it_m3_solo.sh`）——差的是争用而不是代码。**本轮没有放宽那个 60 秒窗口，也没有改任何断言**；七片仍按容器亲和度切分（`scratch/p4_it_shards.sh`），最终 187 passed / 0 failed。该边界仍因 `BLOCKERS.md` 处于 IDE 待审锁定状态而无法单独立条。
- `config/ide_acceptance.json` 的 23 组需求仍全部 `pending`：P4 的证据够写进 `PROGRESS.md`，但把 `state` 翻成 `passed` 需要按 `test_ide_baseline.py` 的要求同时给出 `automated_evidence` 与 `integration_evidence`，属最终验收会话的工作，本轮不擅自翻牌。

留痕：本轮四次误判都值得留下。① 变异战役首跑失败时，最容易的做法是把 `quality_status == "evaluated"` 断言放宽成 `in {"evaluated","unknown"}` —— 那正是红线禁止的方向，实际链路是「归档 reason code → `_rejected` 正文 → 窗口旧格式 → `FailureWindow` 拒绝 → runner 否决整次运行」，一路读到 `results.xml` 离线复读才定位。② 为取覆盖率数字，探针先按 `CoverageFile.file` 读字段名报 `AttributeError`（真实字段是 `source`），另一处按 `SimulationCounts.errors` 读也是猜的（该模型只有 tests / failures / skipped）——两处都改成读盘复用真实 parser，而不是再跑一次仿真凑数。③ Lint 的 `errors=0 warnings=0` 单独看毫无说服力（恒 0 也算绿），所以补了故意写坏 SV 的反向对照拿到 `warnings=2`。④ 分片脚本首版为了精简输出给每片加了 `| tail -6`，结果 42 例失败的细节被截掉，什么也定不了，只能整片重跑——取证日志必须完整落盘，汇总另行裁，于是定界脚本（`scratch/p4_it_retry.sh`）改成每片写独立 `.log`。另一次定界弯路：把「存储容器已在位」当默认前提，先怀疑产品回归，直到 `docker ps -a` 看见 `cda-storage-mysql` 是 `Exited (127)` 才改判基建；基础设施结论同样要拿 A/B 证据。工具坑：后台长任务在 `wsl bash -lc "… &"` 里会随会话退出被带走（日志也不落盘），改用工具的后台模式 + `tee` 才稳住 23 分钟战役；PowerShell 仍会打断内联 `for` / 引号 / 管道（本轮 `printf '%s ' \$d` 与 `/proc/<pid>/cmdline` 两次踩到，后又一次把 `| tail -30` 当成 PowerShell 命令解析），一律落 `scratch/*.sh`。探测脚本（只读、不进证据目录）：`scratch/mutation_entry_probe.sh`、`mutation_rejected_probe.sh`、`window_probe.sh`、`raw_xml_probe.sh`、`mutation_progress.sh`、`mutation_report_dump.sh`、`p4_numbers.sh`、`p4_numbers2.sh`、`p4_lint_numbers.sh`、`p4_lint_single.sh`、`p4_lint_control.sh`、`verify_probe.sh`、`p4_module_list.sh`、`p4_it_shards.sh`、`p4_it_retry.sh`、`p4_it_m3_solo.sh`、`p4_it_summary.sh`、`shards_why.sh`、`shards_tail.sh`、`p4_evidence_check.sh`。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

收口卫生与可回查自检：P4 小节里每一个引用路径都过了一遍存在性检查（`scratch/p4_evidence_check.sh`），`scratch/p4_make_verify.log` 里的 `All checks passed!`、`2585 passed, 193 deselected in 1202.28s (0:20:02)`、`tests=7 failures=0 verdict=PASS` 与 `results_checksum sha256:5419abf4…` 逐字对得上正文。会话结束时 `docker ps -a` 只剩两个 healthy 存储容器（`cda-storage-mysql` / `cda-storage-minio`，有意保留给后续使用）与 5 个历史 `Exited (255)` 容器，无孤儿 `pytest` / `verilator` / `make` 进程；集成用例自己启拆的隔离容器已全部回收。**本轮未删除任何 scratch 运行目录**：`docs/scratch-retention.md` §清理入口写死了「实际操作必须逐项 `--run-id` 并得用户批准、禁止通配符与全量 apply」，所以只刷新盘点数字（见下方《仓库瘦身审计》），不用命令删文件。

## P2 集成证据（真实统一实例 + 真实浏览器会话）

计划第 260 行「浏览器使用真实后端创建项目/设计……记录截图和操作证据」本轮部分补齐。环境全部实测（不是推断）：存储容器 `cda-storage-mysql` / minio → v3 隔离统一实例 `127.0.0.1:8101`（一次性库 `cda_unified_scratch_23d021d9e052`，PID 2176）→ 同源边缘 `127.0.0.1:8100`（`scripts/serve_web.py --dist web/dist`，PID 1601）→ 登录复用既有开发者账号 **xtp111**（不新建账号、不碰口令）。匿名 `GET /api/v3/health` 200、`GET …/designs` 401，证明统一 IDE 路由只装配在该隔离实例上（实时库名不满足 `cda_unified_scratch_<12hex>` 条件，见 `app/api/v3/app.py:314`）。

真实产物（均可回查）：

| 环节 | 真实结果 |
|---|---|
| 模板建 Design | design `80eb7ec2690c4218a39a5635288ba599`，key `p2_fifo_viewer`，top `fifo`，来源 `registry:fifo:legacy`，`created_by user:local-admin · 2026/12/5 00:49:31`；Overview 直接回显 `rtl/fifo.sv 2590 bytes sha256:f14bb4da…`、source draft v0 `sha256:5e2ec7c5…`、structure draft v0 `sha256:fd760df4…` |
| Revision 1 | `aa674f798b7d4eccbba87712943ca6e1`，parent none，1 file，snapshot `sha256:6a5aa5f457e1a7f50cfb18b9823ee3c5739ce32267947684d50da15b597727d8`（`POST D/revisions` 201） |
| ZIP 导入 | `POST D/imports` **201**（session `c6ee354fd112480d8c52f9110f8866c1`）；预览如实给出 archive `sha256:8b89d922…` / 2808 bytes unpacked / `rtl/fifo.sv 2741 bytes sha256:8824af9a…` + `rtl/p2_defs.svh 67 bytes sha256:94dedf36…`，并提示「存在同名冲突，应用默认拒绝覆盖；需要显式 overwrite=true」；勾选后 `POST D/imports/{id}/apply` **200** → 「Applied 2 file(s). Source draft is now v1.」 |
| Revision 2 | `9581de2cb3cc48aa9957d98737328e62`，parent `aa674f79…`，2 files 2808 bytes，snapshot `sha256:d2282470ab48c22117ef66f1e5668b4c09572a92cb688e49fe709d633077fc38` |
| Revision 列表 | 「2 of 2 revision(s) loaded.」（签名游标，`CDA_IDE_CURSOR_KEY` 已补） |
| 服务端 diff | hunks 真实：`@@ -1,3 +1,5 @@`（2 增）、`@@ -9,10 +11,9 @@`（1 删 1 改），行尾 `\r` 原样可见 |
| Monaco 并排 Diff | 点 Compare side by side 后 `.monaco-diff-editor` 真实挂载（670×460），`.editor.original` / `.editor.modified` / `original-in-monaco-diff-editor` / `modified-in-monaco-diff-editor` 四容器齐备；console 0 error / 0 warn |
| 结构画布 | `canvas.blocks-canvas` 690×371；合成 pointerdown/up 落一个 register 块（id `m1`，端口 d/clk/rst/q，2 warnings）；导入 `scratch/p2-import/p2-diagram.json` → staged 面板 → 勾选替换 → Apply → 2 blocks · 1 net（`reg_a.q → reg_b.d`）；Save → 「Saved structure draft v1. Semantic sha256:c395cb879bc2cc76ee608fafff640a5e354329aab05554ddddf2375f0729a7ec.」 |
| dirty 守卫 | 有未保存改动时点侧栏 Runs：URL 不变、`.unsaved-guard`（`role="alertdialog"`）弹条出现，文案「Unsaved local edits / Opening /workspaces/local/default/dev/runs discards the unsaved canvas edits. / Keep editing / Discard and continue」；Keep editing 后弹条消失、仍在 /canvas、2 blocks 未丢 |

### 发现并修复的真实缺陷：页内 Reload 不重新播种

- **现象**：在画布页内导入并 Save 到 structure draft v1 后点「Reload from server」，顶部 chip 已是 v1，但画布变成 **0 blocks · 0 nets**、提示回到「Saved through v0.」；整页重新进入则正确还原。服务端数据完好（同会话 `GET …/structure/draft` 200，`blocks = [b_reg_a, b_reg_b]`、`nets = [n_ab]`）——**不是数据丢失，是展示层读到了旧缓存**。
- **根因**：`reload()` 只把 `epoch` 加一，而点击那一轮渲染里 `seed` 仍是**上一次**读数（页内 Save 不刷新 `loaded.data`），编辑器按旧草稿（v0 空文档）重新播种；新读数到达时 `editorEpoch` 已不再变化，永远不再重播种。
- **影响面**：不仅限于 Save 后——只要两次读数不同（他人写入、导入后未刷页）就会发生 Reload 后画面不变；用户看到「服务端的当前草稿」与实际画布不一致，容易误读为改动被丢。
- **修复**：`web/src/pages/DesignCanvasPage.tsx` 的 `editorEpoch` 加上服务端读数身份（`seed.version:seed.checksum`）；`epoch` 仍然保留，否则「服务端内容未变但本地有未保存改动」时 Reload 不再兑现「丢弃本地改动」。
- **验证**：新增用例 “re-seeds the canvas from the refetched draft after Reload”（并断重新播种后必须带走新 ETag，否则下一次保存会拿着已作废的 `If-Match` 去撞 412）。**反向对照**：把修复行临时还原后同一用例 **failed**（`canvasReady` 等不到 producer，即画布仍空），证明用例真能抓住该缺陷而非恒绿；随后已恢复修复行。

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | `out/gate-typecheck.txt`，exit 0 |
| `npm test -- --run` / `npx vitest run`（`web/`） | **61 files / 572 tests passed**，37.52s（571 → 572） | `out/gate-vitest.txt`，exit 0 |
| `npx vitest run src/pages/DesignCanvasPage.test.tsx -t "re-seeds"` | **1 passed / 21 skipped**，180ms | `out/vitest-reload.txt` |
| 同用例 × 未修复代码 | **1 failed**（反向对照，仅临时改一行、已恢复） | `out/vitest-reload-buggy.txt` |
| `npm run build`（`web/`） | 成功，848 modules transformed、`built in 757ms`；`main-tkQVWSVA.js` 537.11 kB、`CodeDiff-lb8QmcxX.js` 2.24 kB；仅既有 chunk 体积告警 | `out/gate-build.txt`；边缘 8100 已在托管该哈希（`curl` index.html 比对一致） |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《dirty 守卫》小节 | — |

未取证（必须说清的边界）：

- **本节取证到此为止，由用户裁定定性（2026-12-06）**：原话「p2 不需要收集证据了，我检查过正常的，你直接到 p3 再继续」。因此下面几条**不再计划补齐**：像素级目视确认由用户本人完成，Agent 侧不声称自己「看过」，也不把上面表格里的 DOM / 尺寸 / 状态码结论改写成「已看屏验收」。本来要做的两件事（本机 Chrome+CDP 重跑像素取证、为该边界单立 `BLOCKER-015`）因此取消，`BLOCKERS.md` 也没写那一条；P3/P4 全程未改 `web/`（P4 的前端三门禁只是重跑既有 68 文件 / 686 项），所以本轮定性不会使上面的展示层结论失效。仍成立的限制：Reload 不重新播种那个真实缺陷是在这一轮浏览器操作里发现的，已修并有回归用例（见上）。
- **截图只拿到一张**：`artifacts/p2-ide-02-design-overview.png`（Overview 真实回显）。后续 `take_screenshot` 均返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE … visible=false, attached=false, cdpAttached=true, visibilityState=hidden`，请用户切前台后复查仍 hidden，最后 browser-use MCP 通道整体断开（`list_pages` 也返回 transport error）。因此 **Monaco 并排两侧的逐行外观、diff 行着色、画布渲染观感仍未经像素级确认**；上表结论全部来自 DOM 查询、尺寸读数与网络状态码，不宣称「看过」。后端 8100/8101 本轮结束时仍在 200。
- hidden 状态下 Monaco 不做绘制（`.view-line` 只 2 条、`.margin-view-overlays` 子节点 0）——**不能据此判定渲染缺陷**，也不能据此宣称已渲染完成。
- 编辑器内输入无法自动化：`textarea.ime-text-area` 为 `readonly=true`（Monaco 走 EditContext 输入通道），CDP 合成键事件进不了 model（`Control+End` / `Enter` / `x` 均无效，状态仍 Saved），`fill`/`click` 作用于 Monaco 容器或 `<canvas>` 会 5000ms 超时。这是自动化链路限制，不是应用缺陷：`RtlEditor.tsx` 传的是 `readOnly={disabled}`，而 `disabled = !canManage || revisionId !== ""` 在本轮为 false，编辑器本可写。本轮改用 ZIP 导入与画布 JSON 导入产生真实内容改动，**Files 页的编辑态 dirty 链未走浏览器**。
- `Discard and continue` 分支未走浏览器（弹条后通道断开），仅由 `DesignCanvasPage.test.tsx` “asks before leaving the canvas with unsaved edits” 覆盖。

留痕：本轮两次误读都是**同一个 `evaluate_script` 里触发事件后立即读 DOM**——React 尚未 flush，于是把「已生效」读成 0 blocks / guard 仍在，下一次调用重读才正常；这不是页面缺陷。对比表单初次填写把 Base 与 Compare 都选成了 Rev 2（改用显式 revision id 重设）。ZIP 脚本首版用 `read_text` 触发 universal newlines，把基线 CRLF 归一成 LF 会让并排 diff 整篇变红 —— 改为 `open(newline="")` + 按基线行尾拼接，并用「本地基线 raw sha256 == 服务端 draft 摘要 `f14bb4da…`」反向证明字节一致；临时脚本与素材留在 `scratch/tools/prep_import_zip.sh`、`scratch/p2-import/`（已 gitignore，不进证据目录）。本轮未执行商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

## 历史范围状态（不代表新双画布目标已完成）

| 领域 | 状态 | 说明 |
|---|---|---|
| 基础工程与 FIFO 真仿真 | 已完成 | Verilator + Cocotb，原生 `results.xml` 计数判定 |
| LLM record / replay 与自动 Debug | 已完成 | 四个固定缺陷样本有真实修复与回归记录 |
| 覆盖率与变异测试 | 已完成 | 结论只来自工具报告；变异语料与私有工作区忽略入库 |
| 设计阶梯 | 已完成 | FIFO、async_fifo、APB、UART、SPI、AXI-Lite 已有真实 Verilator 证据 |
| 形式 / 综合 / 网表 / 后端 | 部分完成 | 代码与契约已实现；本机工具缺失，不能声明端到端 PASS |
| 波形、失败现场与 Regression | 已完成 | 原生报告、波形、固定基线与版本化下载已接通 |
| MySQL / MinIO 持久化 | 已完成 | 元数据与字节分层；启动只校验 schema，不隐式迁移 |
| 企业 API、Scope 与鉴权 | 部分完成 | `local_token` 已通过真实浏览器登录与数据库活跃会话核验；真实 OIDC IdP 仍受阻 |
| 独立 Worker 与分布式恢复 | 已完成 | 真实 Docker、双 Worker 失联、fence 与旧 Attempt 隔离发布已验收 |
| Design / Revision / Diff | 已完成 | 服务端 Draft CAS、不可变 Revision、恢复、文件索引与 Diff |
| Verification Task / Plan | 已完成 | 一个 Design 多个 Task，每个 Task 多个不可变 Plan 与多次 Run |
| Workspace Canvas | 已完成 | 阶段 A–F 已完成产品外壳、Design 工作台、Verify、All Runs、独立 Reports、Settings 与旧代码清理 |
| 历史产物清理 | 部分完成 | dry-run 773 个候选 / 590.08 MiB；首批批准的 620 个 simulation 已删除，153 个未批准候选保留；后续批次仍待逐项授权 |
| 旧 v2 工作流 | 前端入口已移除 | 活动 Router、Sidebar、TopBar、WorkspaceFlow 不再 import v2 页面或 client；旧路径显示迁移说明，不请求 `/v2/*`。Vite 不代理 `/v2`；静态服务可选旧消费者代理与后端 compat_v2 保持独立，历史数据未修改 |
| 仓库文档精简 | 已完成 | README、根 PROGRESS 与 `docs/progress.md` 已去重；本地链接校验通过，历史细节转 Git 追溯 |

## 最近真实验收基线

| 日期 | 范围 | 真实结果 | 证据 / 备注 |
|---|---|---|---|
| 2026-11-23 | v3 产品化前端阶段 F：旧代码清理、文档与真实验收 | 前端 **47 文件 / 432 项通过**；typecheck/build 通过；WSL 后端单元 **1891 passed**；Ruff 通过；隔离统一实例端到端 **PASS（7/0/0）**；浏览器主流程、720px 窄屏与 Providers 正则复验通过 | 旧 v2 client/Provider/TokenGate、页面、Run 查看器及专用组件已清理；生产入口可达 103 个模块，活动源码旧导航命名、v2 import 与 `/v2/` 调用为 0；`scratch/unified-live-74fb7cc82dfe/e2e-verification.json`（run `61420b10d2b444d8a88757af615ac37b`，XML `sha256:2283f633…`）；12 张截图 `artifacts/v3-product-phase-f-01…12…png`；Providers 5 个标识字段通过浏览器 `v` 模式编译，非法值 `checkValidity()=false`，console error 0 |
| 2026-11-23 | v3 产品化前端阶段 E：Settings 信息架构与管理 UI | 前端 **80 文件 / 694 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过；真实实例 `/api/v3/health` 200（auth=none）、`/api/v3/spaces` 返回 3 个授权空间、`/settings/providers` 返回 200；该实例 workflow-profiles 为 404、Registry 返回 0 条 | Profiles/Providers/Access/Model 四路由拆分；Workflow Profiles 与 Registered Tools 分栏；Registry 创建、追加不可变 Revision、启停/Tombstone 使用真实 API；健康仅展示服务端回报、来源、TTL 与过期状态；Test Connection 明确禁用；Viewer 与 auth=none 只读；未修改后端契约、数据库或 compat_v2；真实浏览器验收留待阶段 F |
| 2026-11-23 | v3 产品化前端阶段 D：独立 Reports 与 ReportView | 前端 **79 文件 / 683 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过；活动源码旧导航命名、v2 import 与 `/v2/` 调用扫描为 0 | Reports 仅合并 `manifest != null` 的真实记录并按 Run 去重；Report 复用 Run 加载与 pinned Manifest；Status/Diagnostics/Results/Artifacts 分层；XML 可读视图与下载均校验 checksum；BLOCKED、无 manifest、无 waveform/coverage、Viewer 只读与 503 状态有测试；未伪造 Testcase/Assertion 明细 |
| 2026-12-03 | v3 产品化前端阶段 C：Verify 与 All Runs | 前端 **79 文件 / 678 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过 | Verify 固定不可变 Revision/Plan；All Runs 关联真实 Design 并提供客户端搜索、State/Design/Workflow 筛选与时间/时长/状态排序；明确最多 100 条、无服务端分页；404/503 显示能力未启用，403/409 有明确状态 |
| 2026-12-03 | v3 产品化前端阶段 B：Design 工作台 | 前端 **78 文件 / 670 项通过**；`npm run typecheck`、`npm run build` 通过 | 文件树、RTL/Diagram、Inspector、Problems、Revision History 与 Design Runs 接入同一 Draft；保留 CAS 409 本地修改、显式恢复确认、幂等提交与 viewer 只读；侧面板按需挂载 |
| 2026-12-03 | v3 产品化前端阶段 A：外壳与路由 | 前端 **76 文件 / 664 项通过**；`npm run typecheck`、`npm run build` 通过；活动源码扫描旧导航命名、v2 页面 import 与 `/v2/` 调用均为 0 | `/`、`/workspaces` → `/projects`；三组导航 Workspace / Verification / Settings；顶栏只保留品牌、工作区切换与用户菜单；旧 `/canvas`、`/canvas/legacy`、`/runs/new`、`/artifacts` 显示迁移说明；401/503 有明确状态 |
| 2026-12-02 | 隔离统一执行实例：v3 Runs/Results 真实接通 | 一次性 MySQL+MinIO+v3+Worker 常驻实例受管仿真 **PASS（7/0/0）**；`probe_unified_routes` 期望 7/7 路由装配、总路由 108；浏览器登录 → Runs 见 PASSED → Run 详情 `results_xml_verified` + 7/0/0 + 可下载 manifest/results.xml；前端 **75 文件 / 668 项**（含 TokenGate 修复 2 例）、typecheck/build 通过 | 证据 `scratch/unified-live-953fcd676029/e2e-verification.json`（run `7b23f80f46c74ac3b941a971785f8347`、results.xml `sha256:e4dff9f1…`）；截图 `artifacts/accept-step*.png`；实时 `cda_test`/`cda_main`/现有桶未写一个字节，未用全局 prune |
| 2026-12-02 | 前端流程收口：v3 工作区提为主入口 | 前端 **75 文件 / 666 项通过**（`npm test`）；`npm run typecheck` 与 `npm run build` 通过（built in 704ms）；后端本轮未改动 | 侧栏拆成 Workspace（v3）/ Legacy console（v2）/ Enterprise / Settings 四组；新增 `web/src/lib/workspaceLink.ts` 与 5 个用例，`SidebarNav.test.tsx` 由 3 例扩到 7 例；Canvas 入口直达最近打开的设计画布 |
| 2026-12-01 | v3 图 → RTL 候选 + 控制台恢复收口 | 后端单元 **1891 passed / 0 failed**（`pytest tests/unit`，104.88s）；`ruff check app tests` → `All checks passed!`；前端 **74 文件 / 657 项通过**（`npm test`），`npm run typecheck` 与 `npm run build` 通过 | 新增 `app/design/diagram_rtl.py` 与 `POST /api/v3/workspaces/{t}/{p}/{w}/designs/{id}/generate`；新增后端用例 17 个（`test_diagram_rtl.py` 12 + `test_diagram_api_v3.py` 5）、前端用例 6 个（`GenerateRtlPanel.test.tsx`）；同轮修复 20 个既有失败 |
| 2026-12-01 | 旧 v2 退役阶段 4b（删除旧执行源码） | 全量 pytest **1943 passed / 53 deselected / 0 failed**（`EDA_DOCKER_IMAGE=cda-eda:6.9`，1220.10s，退出码 0）；`ruff check app tests` 与 `ruff check tests` 均 `All checks passed!`；collection **1943/1996 collected，0 errors**；真实启动 smoke **PASS**：v3 `/api/v3/health` 200（`version=0.3.0`、`mode=enterprise`、`auth=none`、`storage_backend=minio+mysql`、`legacy_api=false`）、边缘 `/api/v3/health` 200、边缘 `/v2/runs` 410 且 body `code=V2_API_RETIRED` | 删除 `app/api/v2` 7 个源文件、`app/workflow/v2` 16 个源文件、17 个测试文件，并在 6 个测试文件内删除仅属旧链的用例；未注入镜像的基线为 `4 failed / 1939 passed`，4 例均已定位为环境或白名单问题并单独复验（3 个 docker 用例带镜像 → `3 passed in 162.91s`；隐藏路径白名单更新后 → `5 passed`），fail-closed 设计未弱化。smoke 脚本 `scratch/p4b-v3-smoke.sh`（:18001 v3 + :18080 边缘）；未配置 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 时 v3 内部 `/v2/runs` 为 404（兼容路由不装配），属预期 |
| 2026-11-30 | 旧 v2 退役阶段 0 | 独立 scratch 统一 API → Worker → Docker → Cocotb → 原生 XML **PASS（7/0/0）**；当时历史映射 **BLOCKED（0/18 合格）** | runtime 证据 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json`；历史证据 `scratch/v2-retirement-phase0-history-candidates-verified.json`，见 `BLOCKER-011`（已关闭，实时映射改由合格归档完成） |
| 2026-11-30 | 旧 v2 退役阶段 0 本地归档 | 真实归档 18 Artifact / 114,924 bytes 导入随机 scratch；visible **7/0/0**、hidden **3/0/0**；ledger 回填与 v3 原生读取、公开/viewer 下载、私有证据拒绝均 **PASS** | 证据 `scratch/v2-retirement-phase0-archive-import-c7575d5ec0bd/verification.json`，SHA-256 `8110ecc7f4c6d83538b50bd72dfb9de1efea210f0325194f2bfa50ac685922e4`；仅验证隔离副本，不代表实时 `cda_test` 已映射 |
| 2026-11-30 | 旧 v2 退役阶段 0 收口（实时迁移前） | 汇总 **BLOCKED / PARTIAL_BLOCKED**；定向 **23 passed**；隔离归档导入 PASS；JSON 解析与 diff check **PASS** | 汇总证据 `scratch/v2-retirement-phase0-verification.json`，SHA-256 `0b0da2e1779e31aca021a9ba637ea027ca79ded4d15045f6a7ce0ce8b42b9b72`；生成于实时迁移之前，实时历史映射随后已关闭 |
| 2026-11-30 | 旧 v2 退役阶段 0 实时迁移前置 | 用户已批准实时 test 迁移；只读守卫探测实际退出码 1：`cda_test` 被拒绝，scratch 正例退出码 0 | `require_unified_scratch_name()` 只允许 SCRATCH profile 与 `cda_unified_scratch_<12hex>`；登记 `BLOCKER-013`，未写实时数据库或 MinIO |
| 2026-11-30 | 旧 v2 退役阶段 0 实时迁移代码 | 受控 test schema 入口完成；定向 **43 passed**、真实 scratch MySQL **1 passed**、相关历史/退役 **20 passed**；Ruff 与 diff check PASS | 仅精确 `test/cda_test` 且显式确认时允许追加统一 DDL；`main`、非精确 test 与 scratch 边界不变；`BLOCKER-013` CLOSED，未写实时库 |
| 2026-11-30 | 实时存储恢复 | MySQL 已从 Ubuntu 原数据目录恢复；`schema-verify --profile test` PASS，18 个历史 Run（9 PASSED / 9 BLOCKED）恢复 | 根因是 PowerShell 启动 Compose 时 `/home/aw/...` 被 Docker Desktop 解释到自身发行版；改由 WSL 执行后挂载正确。冷备份 SHA-256 `d22dbd4e17321c890c0502c5bb396b4e8f1236e1362b991d2c0cf736a654c720`，含私钥，仅限本机敏感备份 |
| 2026-11-30 | 旧 v2 退役阶段 0 正式备份诊断 | 正式 `unified-backup` **fail-closed**；596 个 Artifact 中 26 个对象不一致，全部为既有测试篡改字节；17 个被孤儿索引行引用 | 18 个历史 Run 的 18 个报告 Artifact 共 1,422 bytes 且字节完整；坏对象不在历史 Run 上，但整库备份仍不合格。证据 `scratch/v2-retirement-phase0-live-artifact-diagnosis.json`，SHA-256 `0fecb08202e1490debfea57da257cd928918f52ed03f1898342ecdc95149f83a`；登记 `BLOCKER-014`，未应用 schema 或导入归档 |
| 2026-11-30 | 实时存储字节级冷备份 | 用户批准后停止 MySQL/MinIO，生成只读源目录冷备份；SHA-256 校验两项均 OK，容器重启后 healthy | `scratch/storage-cold-20261130T155639Z/`；MySQL `504e069462c51c584b3bb7e6126905ce19be0c0b259e74dc80c1c6ab067b796b`，MinIO `7c95fa36625a2f6613b4a25017ccb4140767992340b7e557094d5c2b5c61a41f`。仅作为回滚证据，26 个坏对象原样保留；`BLOCKER-014` 迁移阻塞 CLOSED，完整性缺陷作为残留风险保留 |
| 2026-11-30 | 旧 v2 退役阶段 0 实时 test 迁移 | 真实归档导入 live `cda_test` / `cda-artifacts-test`：`platform_runs` 18→19、`artifacts` 596→614、`platform_legacy_runs` 0→1、`platform_unified_history` 0→1，`platform_unified_checkpoints` 保持 0；v3 原生详情 / 报告 / 列表 / 固定版本下载均 200，匿名 401，hidden、私有报告、ZIP、错误版本与不可见 scope 均 fail closed | 证据 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；先决字节级冷备份 SHA-256 两项校验 OK；未启用 unified runtime、未写 checkpoint、未改写历史字节 |
| 2026-11-30 | 旧 v2 退役阶段 0 消费者盘点 | 仓库内扫描 **PASS**：运行时活跃 `/v2` 字面量 0、新鲜构建 `/v2` 0；前端 **73 文件 / 652 项**、typecheck/build、后端定向 **15 passed** | 证据 `scratch/v2-retirement-phase0-consumers-confirm.json`，SHA-256 `c97bc555fad9a7b11a1c026540d1716a10b7efc9f262320220aa2dae3b0c1e23`；仓库外四项已由用户确认无旧依赖或已迁移，410 与代理拆除仍未执行 |
| 2026-11-30 | 旧 v2 退役阶段 3 | 后端定向 **52 passed**；前端 **73 文件 / 652 项**、typecheck、build、Ruff 通过；构建产物 `/v2/` 调用为 0 | v3 原生历史路由与显式 Scope 映射已验收；410、代理拆除和旧执行链删除未执行，证据在 `scratch/v2-retirement-phase3-verification.json` |
| 2026-12-01 | 旧 v2 退役阶段 4a | 后端定向 **14 + 57 passed**、真实集成 **8 passed**；前端 **73 文件 / 652 项**、typecheck/build、Ruff 通过；真实 8099 同源入口 `/v2` 五个 GET 路径 + POST + HEAD 全 **410 `V2_API_RETIRED`**，`/api/v3/health` **200**（`minio+mysql`、`legacy_api=false`），`/` **200 HTML**；构建产物 `/v2` 调用 **0**、`/api/v3` 31 | 证据 `scratch/v2-retirement-phase4a-verification.json`，SHA-256 `23a7dbf81392afdb3249603be97cfd684ac1d30cd782262ab9d381d67539abc2`；探测原文 `scratch/v2-retire-410-probe.txt`，SHA-256 `c4394fd87edb9382c48b5795e3b402fbd520ca27a7bef3f320b0ae2784eef9a3`；旧执行源码与历史数据未删除 |
| 2026-12-01 | `BLOCKER-014` 受控修复 | 两个篡改测试在覆盖前保存权威字节、`finally` 写回，`_purge` 增删 `platform_design_files`；历史 **26** 个坏对象按 fixture 原字节修复（拒绝 0），**126** 个孤儿索引行清理（余 4 行属现存 Design）；修复后诊断 626/626 → 完整集成 652/652 → 修复后复跑两例 658/658，三次不一致均为 **0**、sidecar 全有效；真实全量备份两次 **PASS**（修复当时 1,304 对象；幂等复跑后 **1,316** 对象、`verify_matches=true`）；孤儿索引行复核 **0** | 证据 `scratch/tamper-object-repair-result.json`（SHA-256 `75956c146ee4e85c05aee046fb6565a7fde927996f65d46eac2fbc97a937ff40`）、`scratch/design-files-orphan-purge-result.json`（SHA-256 `520645dcd27be789728bb058f25b8c6ab9c455d3181195f0967af7f3e77a731e`）、`scratch/v2-retirement-phase0-live-artifact-diagnosis.json`（SHA-256 `7351ab7caaff01b01588eadf637761235a7448253e14aea67286f06c49f43032`）、`scratch/design-files-orphan-probe.json`（SHA-256 `61baa9c877727aad47cacaba6dffef5dea118f9f5d121e5176a40d0efe75609a`）；终态备份目录 `scratch/backup-check-test-postfix-20261201T125114Z`，manifest SHA-256 `5fa77cb53ef222ac546f531dca775f7d2b7c3f9e9d9294330a866cc20d6227e4`；脚本 `scratch/tamper-verify-rerun.sh`、`scratch/tamper-verify-final.sh` |
| 2026-11-29 | 受管容器、镜像与卷治理 | 后端单元 **2135 passed**；定向 **121 passed**；Ruff 通过 | 回收 222 个遗留容器、5 个旧镜像标签、134 个匿名卷；只剩 2 个 compose 容器 |
| 2026-11-30 | 本地开发者登录 | 后端定向 **85 passed**；前端 typecheck、build 通过；前端 **72 文件 / 634 项通过**；Ruff 通过 | 用户确认浏览器登录成功；MySQL 有 1 个未撤销活跃会话，`display_name=xtp111`；错误密码返回 401；验收详情见下方“本地登录与存储恢复”，成功截图按用户要求省略 |
| 2026-11-30 | scratch 历史产物 dry-run | **773** 个候选 / **19,183** 个文件 / **590.08 MiB**；**1,113** 个文本引用为 0；WSL 持有租约为 0 | Windows 原生只读遍历 + WSL `flock`；逐项清单在 `scratch/cleanup-dryrun.json`；该次 dry-run 未执行删除 |
| 2026-11-30 | scratch 首批批准清理 | 清理器定向 **24 passed**；Ruff 通过；实际删除 **620** 个 simulation / **523,755,796 bytes（499.49 MiB）** | 批准清单 SHA-256 匹配；删除清单与批准清单逐项一致；批准目录剩余 0、未批准候选缺失 0；结果在 `scratch/cleanup-apply-result.json` |
| 2026-11-29 | MySQL / MinIO 与集成回归 | 首轮 **129 passed / 3 failed**；3 例均为未注入 `EDA_DOCKER_IMAGE` 的 fail-closed，补 `cda-eda:6.9` 后定向 **3 passed** | MySQL bind-mount 异常已通过重建 compose 容器恢复，数据未删除 |
| 2026-11-28 | Verification Task / Workspace Canvas | 后端 **2067 passed**；真实 MySQL 定向 **36 passed**；前端 **69 文件 / 610 项通过**；Ruff 通过 | 三份真实 Run 均为原生 XML `7/0/0`；证据在 `artifacts/verification-task-34d34a1c9a2b/` |
| 2026-11-28 | 统一 Design-to-EDA H 验收 | 后端 **2038 passed**；存储集成 **33 passed**；前端 **68 文件 / 600 项通过**；Ruff 通过 | 真实 Docker、双 Worker 失联接管、同源浏览器与回归对比；详见统一验收文档 |

最近一次完整命令输出仍以相应测试进程、JUnit、原生 XML 与归档 Manifest 为准；上表只是索引，不替代原始证据。

## 图 → RTL 候选（v3 生成端点）

状态：**后端契约与前端面板已接通**。生成是候选，不是验证结论。

- 端点：`POST /api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/generate`，授权 `Action.EDIT_DESIGN`。只返回候选源码与可判定的检查结果，**不写 Draft、不建 Revision、不产生任何 PASS**。
- 生成前的确定性检查（图本身能判定的错误直接 422，且不调用模型）：端点不存在、连线方向、位宽不一致、块名/端口名重复、缺 io 块、`design_key`/`top_module` 与登记记录不一致。
- 生成后的逐项对齐：模块数必须为 1、顶层名一致、端口集合（名字/方向/位宽）不增不减、拒绝 `` `include `` 与 TODO/FIXME 占位。对不上重试一次（`MAX_ATTEMPTS=2`），仍不对就 fail-closed 报错，不返回"看起来能用"的代码。
- 宽度只在字面量可解析时比对；`DATA_WIDTH-1:0` 这类符号宽度记 warning，不猜一个值。
- 规格取 `app/verification/registry` 的只读副本；未登记的设计只用需求文本，并在响应 `spec_source` 里注明来源。
- 未配置 LLM 时返回 503（`LLMUnavailableError`），不伪造源码。
- 前端：v3 画布（`/workspaces/:t/:p/:w/designs/:id/canvas`）在块图下方新增 `GenerateRtlPanel`——需求 ≥ 8 字符 → 生成 → 展示 checks / warnings / provenance / disclaimer → "Apply to draft files" 覆盖同名文件并把 `entry_file` 指向生成的主源文件，然后由用户自己 Save draft → Commit revision → New run。
- 边界：本轮未配置真实 LLM，只有服务层与路由层用例；生成质量与"能通过仿真"必须由后续带 key 的真实 run 提供证据。旧 `/canvas` 入口已改为迁移说明，不再加载只导出 JSON 的旧画布。

## v3 产品化前端重构

状态：**阶段 A–F 已完成**。产品主入口为 Projects，工作区 canonical scope 保持 `/workspaces/:tenant/:project/:workspace`。

- 全局导航仅三组：Workspace（Projects / Designs）、Verification（All Runs / Reports）、Settings（Simulator Profiles / Remote EDA Providers / Workspace / Access）。Canvas、Verify、Revision History 属于 Design Workspace 内部。
- 产品外壳使用 v3 同源 HttpOnly Cookie + CSRF session，不再由 v2 `TokenGate`、v2 health 或 Bearer token 控制；顶栏不常驻展示 API 地址、版本与鉴权模式。
- Projects 从当前身份可见的 space grants 聚合项目与工作区，不声称存在全量 Projects API；有权限时通过真实 `POST /api/v3/projects` 创建。
- 旧 v3 `results` 兼容到 `reports`，`designs/:id/run` 兼容到 `designs/:id/verify`；历史 run 页面已从活动 WorkspaceFlow 移除，旧入口只显示迁移说明。
- 能力边界保持诚实：跨工作区 Runs、服务端 Run 搜索分页、结构化 Testcase API、Simulator Profile 持久化与主动 Provider 连接测试均未伪造。
- 阶段 F 验证：前端 47 文件 / 432 项通过，typecheck/build 通过；WSL 后端单元 1891 passed，Ruff 通过。活动源码无旧导航命名、v2 client/页面 import 与 `/v2/` 调用；旧 v2 专用页面、组件、Hook 和测试已按无活动引用清理。真实隔离实例完成 Design→Draft→Revision→固定 Revision Run→Manifest/XML checksum→原生 XML 判定，结果 PASS（7/0/0）；浏览器完成 Projects、Designs、Canvas、Verify、All Runs、Report、四个 Settings 子页、720px 窄屏与 Providers 正则复验。Providers 原生 `pattern` 的浏览器 `v` 模式兼容问题已修复并新增回归测试；Model / Account 按计划保留。
- 阶段 E 验证：前端 80 文件 / 694 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。Settings 拆为 Profiles/Providers/Access/Model；Registry 健康明确为服务端回报而非主动连接测试，展示 source/checked_at/expires_at/expired；无写 API 的 Workflow Profile 保持只读；Registry 仅使用真实 create/revision/status API， Viewer 和 auth=none 只读。真实本地实例 health 200、spaces 3 条、Settings HTML 200；workflow-profiles 404 与 Registry 0 条按真实能力/空状态展示，未回退 v2。浏览器视觉验收留待阶段 F。
- 阶段 D 验证：前端 79 文件 / 683 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。Reports 只列已发布 Manifest 并按 Run 去重；Report 与 Run 复用真实加载和 pinned Manifest；Manifest/Artifact 下载及 XML 预览前校验 checksum；无 Manifest、BLOCKED、无 Waveform/Coverage、Viewer 只读与 503 不回退均有覆盖。真实隔离实例与浏览器验收留待阶段 F 统一执行。
- 阶段 C 验证：前端 79 文件 / 678 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。All Runs 只声明当前工作区最多 100 条，筛选/排序均在真实返回数据上进行；未新增后端契约。
- 阶段 B 验证：前端 78 文件 / 670 项通过，typecheck/build 通过。Diagram 与 RTL 共享同一 CAS Draft；Revision 恢复必须显式确认并创建新 Revision；Runs 页签按需加载且只显示当前 Design。后端契约、数据库与 compat_v2 未修改。
- 阶段 A 验证：前端 76 文件 / 664 项通过，typecheck/build 通过，活动源码无 v2 页面依赖。后端契约、数据库与 compat_v2 未修改。

## 隔离统一执行实例（v3 Runs/Results 接通）

状态：**已用一次性隔离实例真实跑通**。统一执行链（`overview`/`runs`/`results`/`execution`/`compat_v2`/`unified_regression`）只在「平台库本身叫 `cda_unified_scratch_<12hex>` 且桶叫 `cda-unified-scratch-<同12位>`」时装配；而 `CDA_MYSQL_PROFILE` 三合一地决定平台库、Artifact 索引表与 MinIO 桶，因此**统一链无法叠加在实时 `cda_test`/`cda_main` 上**（否则会把整个 v3 平台库换成空库）。本方案按仓库既有做法另起一次性 MySQL 8.4 + MinIO + v3 + Worker，实时存储一个字节都不碰。

- 启动器 `scratch/tools/serve_unified_isolated.py`，顺序固定：`apply_schema` → `backup()`（**必须在追加统一 DDL 之前**，否则 manifest 带 `unified_*` 迁移标记被 `prepare_unified_inventory` 拒绝）→ `apply_unified_schema()` → `prepare_unified_inventory(...)` → `create_v3_app` → `register_host` → `build_unified_worker` → uvicorn。缺 `backup`+回填时 `RevisionLedgerStore` 会抛「Revision 账本尚未完成验证回填」拒绝装配。
- 隔离边界：库/桶同名 12 位编号、MySQL/MinIO 均 loopback、`require_disposable_name` 通过；退出只 `stop`/`rm -f -v` 自己创建的 `cda-uni-mysql-*`/`cda-uni-minio-*`，**不用全局 prune**；实时库/桶不写。
- 登录：`local_token` 模式。`_provision_local_dev_credentials()` 为隔离实例生成一次性 `scratchdev` 凭据（scrypt 哈希落盘 mode 600，明文只在启动日志打印一次），**不读、不碰用户真实凭据文件**。一次性 bootstrap token 用一次即失效，故路由核对改走 OpenAPI（`probe_unified_routes.py`）。
- 前端同源入口 8100（`scripts/serve_web.py --dist web/dist`，`CDA_V3_UPSTREAM` 指 8101）。产品前端不再读取 v2 health，也不再依赖已删除的 TokenGate；v3 会话、Runs/Results 与设置页独立加载。
- 端到端 `scratch/tools/e2e_unified_instance.py`：登录 → workflow-profiles → 建 design（每次唯一 `design_key` 与 `Idempotency-Key`，同实例可重跑不撞 409/幂等命中）→ PUT draft → revision → 提交 managed-simulation → 轮询终态 → manifest checksum 三方比对（body sha256 / `X-Artifact-Checksum` / run.manifest.checksum）→ `assess_results_bytes(expected_tests=7)` 必为 (7,0,0) → 写 `e2e-verification.json` + `results.xml` + `run-manifest.json` 到实例 state 目录。
- 浏览器验收：登录 → 工作区导航 Designs/Runs/Results → Runs 列表见 PASSED → Run 详情 `simulation · PASSED · results_xml_verified`、Manifest v4、7 tests / 0 failures / 0 skipped、可下载 manifest 与 results.xml。截图 `artifacts/accept-step1-login.png`、`accept-step2-sidebar.png`、`accept-step3-runs.png`、`accept-step4-results.png`、`accept-step4-results-list.png`。

## 统一 Design-to-EDA 实施

状态：**A–I 全部完成**。权威说明见 [docs/unified-design-to-eda-acceptance.md](docs/unified-design-to-eda-acceptance.md)。

| 阶段 | 当前结果 |
|---|---|
| A 库存保护、备份与恢复 | 白名单备份、MinIO 字节校验、隔离目标恢复、重放与故障回滚已演练 |
| B Revision 账本与历史映射 | 独立账本、固定 Workflow、旧记录只读映射与幂等回填已完成 |
| C DAG、outbox、Job / Attempt | 派发幂等、取消、租约、fence、双线程竞争与 Worker 会话失效已验证 |
| D 独立暂存与权威发布 | 条件创建、隔离前缀、发布事务、原生 XML 与逐工具 Execution 已接通 |
| E 统一 API 与兼容接线 | scoped v3 Run、取消/重试、SSE、版本化下载与 V2 兼容写已接通 |
| F Workspace Canvas | 服务端 Draft CAS、2D 画布、Revision 选择与固定运行证据已接通 |
| G Regression | MySQL 权威 Suite / Batch / Baseline，固定 Manifest 与可比性判定已完成 |
| H 真实验收 | 真实 MySQL / MinIO / Docker、双 Worker 失联接管、API 重启、浏览器与全量门禁已执行 |
| I Verification Task / Workspace Canvas | Task/Plan 模型、API、权限、前端与真实 Run 收口已完成 |

### H 阶段关键证据

- 双 Worker 失联：旧 Attempt 的容器仍运行时，同宿主不能接管；确认停止后由 fence=2 的新 Attempt 发布，旧 Attempt 不能覆盖权威结果。
- API 重启：同一持久层重新装配后，会话、排队重试、幂等键、事件页与取消状态保持一致。
- 高级 DAG：Lint 与 Simulation 真实 PASSED；Formal 为 `BLOCKED/NOT_INSTALLED`，Synthesis / Netlist 为 `SKIPPED_DEPENDENCY`。
- Regression：固定 A/B Manifest 与原生 XML，7 个样本均为 FAIL → PASS，`comparable=true`、`simulation=improved`。

### I 阶段关键边界

- Task 状态只有 `open|archived`；Plan 不可变，归档 Task 拒绝追加 Plan 与新 Run，旧幂等重放仍成功。
- Run 固化 Task ID、Plan ID、版本与 checksum；Task/Plan 字段必须成空或成对出现。
- Canvas 不执行 EDA、不自动提交 Revision、不自动启动 Run；Revision 的 RTL 字节是唯一执行权威。

## 旧 v2 工作流退役

- 阶段 0（runtime）：独立随机 scratch MySQL/MinIO 中，统一 API → Worker → Docker → Cocotb → 原生 `results.xml` 链路真实 **PASS（7/0/0）**；五个工具调用均使用批准 managed image，三个临时容器已精确清理且未使用全局 prune。证据在 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json`。
- 阶段 0（历史映射）：实时 `cda_test` 原有 18 个历史 Run（9 PASSED / 9 BLOCKED）全部没有合法 `WorkflowReportV2` 报告，合格候选为 0；对象字节、checksum、sidecar 均完整，但报告结构不符合合同。这些原 Run 按红线保持不动、不作映射；映射样本改由仓库内合格真实归档导入，已完成实时映射（见下条）。原始只读诊断见 `scratch/v2-retirement-phase0-history-candidates-verified.json`。
- 阶段 0（实时 test 迁移）：在仓库内找到合格真实归档 `v2-20261125T062059Z-29d3a524`（18 Artifact / 114,924 bytes；visible XML 7/0/0、hidden XML 3/0/0），成功导入 live `cda_test` 数据库与 `cda-artifacts-test` MinIO bucket。显式 Scope 映射、统一 ledger 回填和 v3 原生读取全部 PASS；公开 Artifact 6 个，owner/viewer 固定版本下载均 200；hidden、私有报告、ZIP、错误版本与不可见 scope 均 fail closed；无任何 unified runtime 或 checkpoint 写入。证据 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；该 PASS 覆盖实时迁移，已启用 v3 原生历史读取。
- 阶段 0 汇总（实时迁移前）：基线、路由映射、独立 scratch runtime、隔离归档导入、外部消费者确认与文档更新 PASS；当时实时历史映射 BLOCKED，汇总 `status=BLOCKED`、`phase0_status=PARTIAL_BLOCKED`。定向 **23 passed**，JSON 解析与 diff check PASS；汇总证据 `scratch/v2-retirement-phase0-verification.json`，SHA-256 `0b0da2e1779e31aca021a9ba637ea027ca79ded4d15045f6a7ce0ce8b42b9b72`。该汇总早于实时 test 迁移，实时结论以下一条与验收基线表为准。
- 阶段 0（实时 test 迁移代码）：用户批准仅对 test profile 启用统一历史 ledger、导入已验收真实归档并建立显式 Scope 映射。受控代码修改已完成：仅精确 `test/cda_test` 且显式 `allow_test=True` 时允许统一 schema，`main`、非精确 test 与 scratch 原守卫不变；CLI 必须 `--profile test --confirm-cda-test`，只追加 DDL，不访问 MinIO、不导入历史、不写 checkpoint、不启用统一执行。定向 **43 passed**、真实 scratch MySQL **1 passed**、相关历史/退役 **20 passed**，Ruff 与 diff check PASS，`BLOCKER-013` 已关闭。正式备份随后因 26 个既有测试篡改对象失败，实时迁移按 `BLOCKER-014` 停止，尚未写实时库或实时桶。
- 阶段 0（仓库内消费者）：TypeScript 运行时导入图从 `web/src/main.tsx` 出发可达 65 个模块，活跃 `/v2` 字面量为 0；旧 `api/client.ts`、`api/provider.tsx`、旧控制台页面与旧 Canvas 组件均不可达。独立 scratch 新鲜构建 10 文件 / 520,892 bytes，`/v2` 路径命中 0；前端 73 文件 / 652 项、typecheck/build 与后端定向 15 passed。证据 `scratch/v2-retirement-phase0-consumers-confirm.json`，SHA-256 `c97bc555fad9a7b11a1c026540d1716a10b7efc9f262320220aa2dae3b0c1e23`。仓库外四项消费者已由用户确认无旧依赖或已迁移；410 与代理拆除在该条记录之后（2026-12-01 阶段 4a）才执行。
- 阶段 1：共享模型、设计注册表、历史报告与只读归档适配已迁到中立模块；旧路径只保留 re-export shim。真实 ZIP 字节对账、隐藏证据拒绝与 **124 passed** 记录在 `scratch/v2-retirement-phase1-verification.json`。
- 阶段 2：旧控制台、独立旧 API、旧执行 CLI 与部署入口已下线；Compose 默认 v3，`/v2` 过渡代理与 Vite 代理指向 v3，历史 CLI 强制显式 Scope。当前定向后端 **88 passed**；前端 **73 文件 / 649 项**、typecheck、build、Ruff 已通过，证据在 `scratch/v2-retirement-phase2-verification.json`。
- 阶段 3（代码收口）：v3 工作区下新增原生历史详情、报告、Artifact 列表、固定版本下载与原始 ZIP 端点；前端历史读取已全部迁移到 v3，旧 Run 仅经显式 Scope 映射解析。真实后端 **52 passed**，前端 **73 文件 / 652 项**、typecheck、build、Ruff 通过，证据在 `scratch/v2-retirement-phase3-verification.json`。
- 阶段 4a 实时动作已执行（2026-12-01）：用户批准“先 410 + 拆代理、源码留观察窗”后，`/v2` 与 `/v2/*` 在 `serve_web` 与 Vite 开发/预览入口固定 **410 `V2_API_RETIRED`**，`CDA_V2_UPSTREAM` 与两处过渡代理已移除；真实 8099 探测与构建产物扫描 PASS。
- 实时历史映射已解除阻塞：用户批准字节级冷备份后，实时 test 统一 schema、真实归档导入与显式 Scope 映射均已真实执行并 PASS，v3 原生历史读取可用（`BLOCKER-011` 已关闭）。原 18 个历史 Run 的报告结构仍不符合 `WorkflowReportV2`，按红线不重写、不伪造，保留为不可迁移的历史事实；迁移样本改用仓库内合格真实归档。26 个测试篡改坏对象与 126 个孤儿索引行已按 `BLOCKER-014` 受控修复记录消除（`BLOCKER-014` 已关闭）。
- 阶段 4b 已执行（2026-12-01）：用户批准敏捷阶段直接删除旧执行源码后，删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件与 17 个依赖旧链的测试文件，并在 6 个测试文件内删除仅属旧链的用例；`re-export shim`（`app/workflow/v2/registry.py`、`app/workflow/v2/schemas.py`）随实现一起删除，生产代码导入统一到 `app/models/workflow_contracts.py`、`app/models/workflow_report_v2.py`、`app/verification/registry.py` 与 `app/api/v3/compat_v2*`。
  - 唯一遗留文件：`app/workflow/v2/dependencies.py`；`DependencyManifest` 指纹闭包把它自身路径硬编码为 `python_support` 角色，删除会让历史 `verification_digest` 失去可复算依据。
  - 副作用（已知、已受理）：把 mutation/formal 等模块导入从 `app.workflow.v2.contracts` 迁到 `app.models.workflow_contracts` 会改变这些设计的 `verification_digest`；v2 执行链已删故无比对场景，v3 回归 diff 会把历史 Run 判为 `REASON_VERIFICATION_CHANGED` 而不是崩溃。
  - `app/tools/eda/bundle.py` 仍刻意不出现在 `app/tools/eda/__init__.py` 的导出中，不得加入 `__all__`，否则同样会改变指纹闭包。
  - 历史数据在任何阶段都不删除：实时 `cda_test` 的 `platform_runs` / `artifacts` / `platform_legacy_runs` / `platform_unified_history` 与 MinIO 历史字节保持原样。

## 容器 / 镜像 / 卷堆积修复

- 根因：受管执行器原默认 `cleanup=False`，容器创建后只停止不删除；匿名卷和一次性 scratch 容器也未回收。
- 默认上限：`CDA_SANDBOX_MAX_CONTAINERS=3`，硬上限 32；超期回收宽限 `CDA_SANDBOX_REAP_GRACE_S=60`。
- 创建前在同一进程锁内先回收 exited/dead 受管容器；仍达上限抛 `ConflictError`，不静默超发。
- 执行器默认 `cleanup=True`，证据落盘后删除容器及匿名卷；`CDA_SANDBOX_KEEP_CONTAINERS=1` 仅用于调试。
- `scripts/reclaim_containers.py` 默认 dry-run，只处理带受管标签、本项目前缀或本项目镜像的对象；compose 容器与具名卷受保护。
- 实测回收：容器 224 → 2，镜像 11 → 6，卷 141 → 7；卷占用 16.88GB → 965MB。
- 剩余 6 个镜像共享底层，真实总占用约 3.635GB，仅约 114MB 可回收；不同 frozen 派生镜像不是重复占盘。

## 本地登录与存储恢复

- 已实现仓库外 `local-dev-login.env`、scrypt 密码哈希、`/login` 页面与 `/api/v3/auth/local/login`；默认凭据文件已由用户在本机配置，权限为 `600`，内容未读取或归档。
- 用户已完成真实浏览器登录并确认成功；MySQL `platform_sessions` 中存在 1 个未撤销、未过期的本地会话，`display_name=xtp111`、`issuer=local`，且 `last_seen_at` 已更新。
- 用户名错误与密码错误统一返回 401；Vite `/api` 代理保留原始 Host 后，开发代理下的错误密码负例返回 401，不再因 Origin/Host 不匹配返回 422。
- 独立浏览器自动化上下文未共享用户 Cookie，在 `127.0.0.1` 与 `localhost` 下均返回 401，未作为成功证据；成功截图按用户要求省略，负例截图保留在 `artifacts/local-token-login-negative-check-fixed.png`。
- `cda-storage-mysql` 曾因 Docker Desktop bind-mount 暂存路径异常退出 127。本轮只读确认空 `cda_test` 来自 PowerShell 启动 Compose 时把 `/home/aw/...` 解释到 Docker Desktop 自身发行版；Ubuntu 原数据目录仍在。完成冷备份后仅从 WSL 重建 MySQL 容器，恢复原库并只读核验 41 张表、18 个历史 Run（9 PASSED / 9 BLOCKED），`schema-verify --profile test` PASS。MinIO 始终挂载 Ubuntu 原数据；未删除数据库卷或 Artifact 卷。

## 未完成项与阻塞

| 项 | 状态 / 影响 |
|---|---|
| `BLOCKER-008`：离线缺 `PyJWT[crypto]` | OPEN；真实 OIDC IdP 登录与依赖锁定未完成 |
| `BLOCKER-011`：实时历史报告无合格样本且缺统一 ledger | CLOSED；实时 test 统一 ledger 已启用、合格真实归档已导入并完成显式 Scope 映射与 v3 原生读取 PASS。原 18 个历史 Run 报告结构不合格，保留不映射，作为历史事实记录 |
| `BLOCKER-013`：统一 schema 守卫拒绝实时 test 迁移 | CLOSED；受控代码修改与回归已完成，实时 test 迁移已实际执行 |
| `BLOCKER-014`：正式备份被 26 个测试篡改对象阻塞 | CLOSED（2026-12-01 完整修复）；两个篡改测试改为覆盖前保存权威字节、`finally` 写回，`_purge` 增删 `platform_design_files`；26 个历史坏对象按 fixture 原字节复原，126 个孤儿索引行清理；诊断 0 不一致，真实全量备份 PASS |
| Formal / Synthesis / Netlist | 本机缺 `yosys/sby/z3/openroad/klayout`；只能返回 `NOT_INSTALLED` / `SKIPPED_DEPENDENCY` |
| 生产部署 | main profile 迁移、真实 IdP、独立 Worker 部署与生产回滚仍需在目标环境验收 |
| Compose Worker | 当前没有企业 Worker service，必须单独部署 |
| 旧 v2 代码退役 | 产品前端阶段 F 已清理旧 client、TokenGate、页面与专用组件；Vite `/v2` 代理已拆除。`serve_web.py` 的可选旧消费者代理与后端 compat_v2 不在本次前端重构范围内，历史数据保留 |
| WebGL | Renderer 仍为 `UNSUPPORTED` 占位，当前固定 Canvas 2D |
| 历史产物清理 | 2026-12-06 复测：正式 `clean_scratch --dry-run` 给出 **1,660 个到期候选**（`scratch/run-*` 共 3,195 个 / 1,043.32 MiB，候选约 605 MiB）；其中 40 个被 `runs/`、`artifacts/` 台账指名改列入保留集 → **建议批准 1,620 个 / 594.56 MiB**。同日按批准执行了存储冷备份与工作区盘稀疏化，并按另一次批准删除了 **4 个遗留容器 + 2 个孤儿匿名卷（−1.101 GB，仅在 vhdx 内部）**；**`scratch/` 运行目录一个未删**，仍等待用户按 run_id 逐项批准（`docs/scratch-retention.md` §清理入口） |

## 历史专题索引

| 历史主题 | 当前权威文档 / 追溯方式 |
|---|---|
| Phase 0–7：基础、FIFO、LangGraph、LLM、Debug、API、Sandbox | Git 历史；[COMPAT.md](COMPAT.md)、[BLOCKERS.md](BLOCKERS.md)、[docs/security.md](docs/security.md) |
| Phase 8 / 8b：覆盖率与变异 | [docs/coverage.md](docs/coverage.md)、[docs/mutation.md](docs/mutation.md) |
| E1 / E1.5 / E2：评测、可重定位性与 CirFix | [docs/benchmark_e1.md](docs/benchmark_e1.md)、[docs/edit_ratio_part2_eval.md](docs/edit_ratio_part2_eval.md) |
| Phase 9–12：形式、设计阶梯、波形、演示后端 | [docs/plan-extended-phases.md](docs/plan-extended-phases.md)、[docs/backend-demo.md](docs/backend-demo.md) |
| 独立开源主流程 v2 第 1–8 项 | [docs/contract_v2.md](docs/contract_v2.md)、Git 历史（`app/workflow/v2/` 执行源码已于阶段 4b 删除，仅留 `dependencies.py`） |
| 平台整改阶段 0–11 | [docs/deployment.md](docs/deployment.md)、[docs/config.md](docs/config.md)、[docs/runbook.md](docs/runbook.md)、Git 历史 |
| RTL Canvas v3 与 UI/UX 迭代 | [docs/canvas-architecture.md](docs/canvas-architecture.md)、[docs/design-tokens.md](docs/design-tokens.md)、[docs/decisions.md](docs/decisions.md) |
| Design Management / Revision / Diff | [docs/design-management-architecture.md](docs/design-management-architecture.md)、[docs/design-to-run-workflow.md](docs/design-to-run-workflow.md) |
| 统一 Design-to-EDA A–I | [docs/unified-design-to-eda-acceptance.md](docs/unified-design-to-eda-acceptance.md) |

## 仓库瘦身审计

### 文档体量（精简前后）

| 文件 | 精简前（行 / 字节） | 精简后（行 / 字节） |
|---|---:|---:|
| `README.md` | 895 / 87,620 | 249 / 11,691 |
| `PROGRESS.md` | 6,171 / 623,491 | 149 / 12,266 |
| `docs/progress.md` | 922 / 96,984 | 55 / 4,169 |

三份主文档由 7,988 行 / 808,095 字节精简到约 450 行 / 28 KB。文档本身只占几 MB；磁盘臃肿主要来自忽略入库的生成物。

校验结果：39 份 Markdown、80 个本地链接，缺失路径或锚点 0；`docs/runbook.md` §4.1 存在。旧进度引用候选仅命中 `AGENTS.md` 的常驻规则。

### 目录占用与清理分类

| 路径 | 实测占用 | 分类 | 建议 |
|---|---:|---|---|
| `scratch/run-*` | 1,171.1 MiB / 2,299 个目录 | 忽略入库的运行工作区 | 优先清理候选；先确认无活跃进程、无文档引用，再用 `clean_scratch.py --run-id` 逐项批准 |
| `scratch/chrome-*` | 635.7 MiB / 13 个目录 | 忽略入库的浏览器 profile 与截图 | 浏览器进程停止、需要的截图归档后可清理 |
| `bench/cirfix/upstream` | 约 680.4 MiB | 忽略入库的第三方快照 | 可由适配流程重建；离线评测依赖它时先保留 |
| `scratch/unified-*` | 67.8 MiB / 50 个目录 | 脚本、验收暂存与构建产物混合 | 禁止整体删除；先迁出仍被引用的脚本，再逐项清理 |
| `out` | 148 MiB | replay、评测与历史输出 | 文档引用 333 处；先迁移引用与归档 replay，禁止整体删除 |
| `artifacts` | 6.2 MiB | 验收证据缓存 | 文档引用 41 处；保留，除非已确认远端权威副本与归档 |
| `runs` | 约 1 MiB | 本地运行 / 回归记录 | 保留到只读归档与校验完成 |
| `examples/*/{generated,out,sim_build}` | 较小 | 忽略入库的仿真生成物 | 无活跃运行时可由 Make 流程重建 |
| `scratch/tools` | Git 跟踪 | 正式维护工具 | 永不随 scratch 整体删除 |

### scratch 到期候选 dry-run 与首批清理

按 `clean_scratch` 同一白名单只读盘点：2,298 个严格命名的 `run-*` 目录中，773 个已结束且超过 7 天，共 19,183 个文件、590.08 MiB；1,525 个目录因未结束、保留或元数据无效排除。候选在 1,113 个 Git 跟踪文本及 `docs` / `artifacts` / `runs` JSON 中的引用数为 0，WSL `flock` 检查未发现持有租约，符号链接或越界候选为 0。完整逐项清单和批次见 `scratch/cleanup-dryrun.json`（SHA-256：`C4BFB18AA7B9EA4A91F930FE9286A596322012882FA4CB68D7E84280DB634F67`）。

| 审批批次 | 候选数 | 约 MiB | 状态 / 建议 |
|---|---:|---:|---|
| `2026-11-20-simulation` | 620 | 499.49 | 已完成：620/620 删除；153 个未批准候选保留 |
| `2026-11-20-coverage` | 35 | 52.01 | 第二批 |
| `2026-11-21-simulation` | 47 | 37.01 | 第三批 |
| `2026-11-21-coverage` | 1 | 1.51 | 可单独审批 |
| 11-20/21/22 的 formal、regression 与 11-22 simulation | 70 | 0.05 | 空间收益很小，最后处理 |

以上候选数和字节数来自 Windows 原生只读等价盘点。2026-11-30 按用户明确批准的 `2026-11-20-simulation` 批次执行实际清理：仅处理清单中的 620 个精确 run_id，每项在租约下重新复核白名单；UTC `2026-11-29T17:59:10Z` 至 `2026-11-29T18:08:26Z` 完成。结果为 `deleted_count=620`、`selected_remaining_count=0`、`unselected_candidate_count=153`、`unselected_missing_count=0`，释放 523,755,796 bytes；完整删除清单与时间见 `scratch/cleanup-apply-result.json`（SHA-256：`E90184DBB86A7AB4FC5AB5D81BB70E11B1DF79BE909406F936FB16401AFAE161`）。后续批次仍未批准，不得删除；继续禁止通配符、全量 apply 或删除整个 `scratch`。

### 2026-12-06 复测（P4 收口；两套只读盘点，未删任何目录）

上一轮审计后 `scratch/run-*` 又胖了（当时 2,299 个 / 1,171.1 MiB，中间的 620 个已按批准批次清掉）。本轮拿了两套盘点：

| 口径 | 实测 |
|---|---|
| 正式入口 `python scratch/tools/clean_scratch.py --dry-run --older-days 7`（WSL） | **1,660 个白名单候选**，输出 `scratch/p4_clean_dryrun.json`（393,697 bytes）；按类型 simulation 1,291 / batch 212 / formal 61 / coverage 60 / regression 36，按日期 1120(82) 1121(52) 1122(19) 1123(309) 1124(244) 1125(604) 1126(226) 1128(124)，最晚一个已是 11-28，即今天新增的运行目录一个都没入选 |
| Windows 原生只读盘点（`scratch/p4_scratch_inventory.ps1` → `p4_scratch_inventory.txt`） | 严格命名 `run-*` **3,195 个**（全部带 `workspace.json`，0 个 `KEEP`）；3,176 个带 `finished.json`（**19 个无结束标记**，不得入选）；合计 46,317 个文件 / **1,043.32 MiB**；mtime 超 7 天 1,678 个目录 / 26,267 个文件 / **605.63 MiB**，其中 1,660 个带 `finished.json` |
| 占用 Top 日期 | 20261206 185.86 · 20261123 145.68 · 20261126 140.94 · 20261205 110.34 · 20261124 90.41 MiB |

两套数字相互印证：Windows 侧「mtime 超 7 天且带 `finished.json`」正好也是 **1,660**，说明白名单余下条件（受管类型、`KEEP`、越界解析）本轮没排除任何额外目录；605.63 MiB 只当空间估算，它比候选集体多算了 18 个未结束目录。

工具坑（必须记）：正式 dry-run 在 `/mnt/c`（drvfs/9P）上极慢——首轮 `timeout 900` 到点被杀且**输出为空**（脚本在最后一次性 `print`，中途杀掉等于什么都没留下，只得到 `scratch/p4_clean_dryrun.out` 这个 0 字节文件），重跑给足预算后从 06:57Z 跑到 07:18:46Z、**约 22 分钟**才落盘。要么先把输出改成流式，要么这类全量盘点直接在 Windows 解释器里跑。

本轮**未执行任何清理**：不 `rm -rf`、不通配符、不全量 `--apply`、不动 `out/` `artifacts/` `runs/` 与数据卷，也不用全局 `docker prune`（5 个历史 `Exited (255)` 容器原样保留）。如需继续，仍按既有方式逐项批准：`python scratch/tools/clean_scratch.py --apply --run-id <run-id>`。

安全清理入口：

```bash
# 默认只列候选，不删除
make clean-scratch

# 逐项确认后再显式执行
python scratch/tools/clean_scratch.py --apply --run-id <run-id>
```

本轮首批实际清理只删除上述 620 个批准目录，未删除其他历史产物、用户数据、`out/artifacts/runs` 或数据卷，也没有使用全局 `docker prune`、`rm -rf scratch`。dry-run 清单与 `cleanup-apply-result.json` 均保留；上一会话遗留的重复扫描和卡在 `drvfs` 的慢扫描已停止，API、浏览器、MySQL 与 MinIO 服务未停止。

### 2026-12-06 Step 2：存储冷备份 + vhdx 压缩（已批准并实际执行）

计划全文在 `scratch/cleanup-plan-20261206.md`（含 §9 执行记录）。本步执行时用户批准范围**只有 Step 2** →
当时**未删除任何 scratch 运行目录、容器、卷或镜像**（`docker ps -a` 仍是 7 个：2 个 Up + 5 个历史 `Exited (255)`）。
Step 1 的容器与卷删除是**随后另行批准**的，见下方《Step 1》小节。

盘点口径修正：正式 dry-run 的 1,660 个候选里，有 **40 个** 的 `run_id` 出现在 `runs/regression.db`、
`runs/archive/20261124T-p4b-chipdesign/chipdesign.sql` 与 `artifacts/` 日志正文中（两套独立口径互验：grep 扫 108 个含 run id 的文件、
Python 逐文件扫 25,194 个，都算出 40）。磁盘代价仅 5,016,058 bytes（4.784 MiB，候选总量的 0.80%），
已全部摘出批准集合并固化为 `scratch/plan_keepset.ids` → **建议批准 1,620 个 / 594.56 MiB**
（11-23 308/144.47 · 11-26 226/134.71 · 11-24 244/90.41 · 11-20/21/22 残余 117/90.56 · 11-25 601/82.37 · 11-28 124/52.03）。
另有非白名单目录 ≈995 MiB，其中 `scratch/chrome-*` 19 个 **862.48 MiB** 是 C 盘上最大的可删单项（本机 `chrome` 进程实测 0）。

**计划原先宣称的“压缩 vhdx 可拿回 ≥14 GiB”已被实测推翻**，三条路径逐条不成立：

- `docker_data.vhdx`（22,901 MiB）**不是任何 WSL 发行版的磁盘** —— 注册表 `Lxss\{…docker-desktop…}\BasePath` 指向
  `Docker\wsl\main`，那里的 `ext4.vhdx` 只有 96 MiB → `wsl --manage` 管不到它；且本版本（WSL 3.0.5.0）的 `wsl --help`
  只列 `--set-sparse <true|false>` 与 `--compact`，**没有 `--safe`**。
- `wsl --manage Ubuntu --compact` 报 `Wsl/Service/ERROR_VIRTUAL_DISK_LIMITATION`（虚拟硬盘不能是稀疏文件）→
  **稀疏化与一次性压缩互斥**，只能二选一。
- guest 内对 docker 数据盘 `fstrim -v /mnt/docker-desktop-disk` exit=0（`sdd` 是 1 TiB 动态盘、
  `discard_max_bytes=4,294,966,784`，挂载选项 `ext4 rw,relatime` 里无 discard），但宿主分配量
  **22,901.00 → 22,901.00 MiB（delta 0.00）** —— 非稀疏 VHDX 无法把 extent 交还给 NTFS。
  guest `df` 只用 8.4 GiB，那 ≈14.5 GiB 陈旧已分配块确实存在，但只剩 Docker Desktop GUI 的
  Disk image size 降额 / Clean-Purge data 一条路，代价是镜像与卷一起没 → 与「既有镜像不重建、不清理」冲突，**未执行**。

实际做完的事（顺序）：`scratch/tools/backup_storage_cold.sh` 冷备份到 `scratch/storage-cold-20261206T085346Z/`
（`mysql-datadir.tar.gz` 7,629,057 B / 303 成员、`minio-datadir.tar.gz` 5,082,114 B / 39,354 成员，
`sha256sum --check` 两个 OK，含真实 `.ibd` 与 16 MB `undo_001`）→ 关 Docker Desktop + `wsl --shutdown`
→ `wsl --manage Ubuntu --set-sparse true`（exit=0，`fsutil sparse queryflag` 确认已转稀疏；真实占用要用
`GetCompressedFileSizeW` 量，`.Length` 对稀疏文件是逻辑长度）→ Ubuntu `fstrim -v /` 回收约 25 MiB（9,132.06 → 9,107.19 MiB）
→ 重启 Docker。

- **净收益：C 盘空闲 34.85 → 35.20 GiB（+0.35 GiB）**，外加 Ubuntu 盘已稀疏化（今后的删除会自动回收）。
- 环境完整性：`docker system df` 逐项与执行前一致（Images 6 / 3.635 GB / 114.1 MB reclaimable · Containers 7 / 213 kB ·
  Volumes 16 / 2.285 GB / 1.395 GB · Build Cache 102 / 2.131 GB）；恢复时 `cda-storage-mysql` 又遗留 `Exited (127)`
  （minio 自愈），显式 `docker start` 后回到 Up (healthy)；
  `pytest tests/integration/test_asset_migrations_mysql.py -m storage_docker -q` → **4 passed in 142.22s**。
- 推论（已被 Step 1 实测证实，见下节）：因为 vhdx 无法经受支持路径收缩，**Step 1 那 889 MiB 只会落在 vhdx 内部（guest `df` 下降），
  不会变成 C 盘空闲**；若目标是缓解 C 盘 92% 占用，应该优先做 Step 3/4（scratch 里的真实文件，合计约 1.5 GiB）。
- 顺带查出一个既有问题（不属本轮改动）：`runs/regression.db` 的 **672 个 ArtifactRef 今天一个都解析不到磁盘**
  （按 `<run_id>/<name>/vNNNN/<filename>` 对 `artifacts/`、`out/`、`scratch/` 逐个探测命中 0），即台账只剩数字与 checksum，
  拿不回原始 `results.xml` → 与 AGENTS 红线 1 的归档要求冲突，需单独会话核实当时是否把 `CHIPDESIGN_ARTIFACTS_DIR` 指向了临时目录。

取证脚本与原始输出全部留在 `scratch/`（`plan_*` 22 个 + `step2*` 5 个，索引见 `scratch/cleanup-plan-20261206.md` §7）；
Step 2 本身未动 `out/`、`artifacts/`、`runs/` 与任何容器/卷/镜像，未使用全局 `docker prune`、`rm -rf scratch`、通配符或全量 `--apply`。

### 2026-12-06 Step 1：删除遗留容器与孤儿匿名卷（已批准并实际执行）

批准范围由用户逐项选定：**只删 4 个**（`cda-diag-mysql` 沿用上轮“保留（保守）”的决定未动）、**只删 2 个孤儿匿名卷**
（旧 compose 的两个具名遗留卷本轮不删）。命令精确到名字，无通配符、无全局 prune，执行于 15:27:05Z–15:27:06Z（1.7 s）：

- `docker rm -v`：`cda-uni-minio-23d021d9e052`、`cda-uni-mysql-23d021d9e052`、`cda-uni-minio-7c60fa88be3e`、
  `cda-uni-mysql-7c60fa88be3e`（四个独立调用均 rc=0）。
- `docker volume rm`：`caf84d71dc9f…`（2026-11-30 建）、`243215a3f808…`（2026-12-06T06:36Z 建），均 rc=0。
- **删前安全门（本轮实测，不沿用上轮记忆）**：`docker inspect -f '{{json .Mounts}}'` 证明四个容器的挂载
  **全是 `/var/lib/docker/volumes/<64hex>/_data` 形态的匿名卷，零 bind mount** → 不含真实库数据（后者在
  `cda-storage-*` 的 bind mount 上）；两个孤儿卷重新核对 `referenced by existing containers: 0`（必须重核——
  其中一个建于上一轮盘点之后，中间我又跑过集成测试）。
- `docker system df` 前后：Containers **7→3**（213 kB→139.3 kB）· Local Volumes **16→8 / 2.285 GB→1.184 GB
  （−1.101 GB）**· Images **6 / 3.635 GB 不变**· Build Cache **102 / 2.131 GB 不变**；卷数 16→8 正好等于
  4 个容器带走的 6 个匿名卷 + 2 个孤儿卷。`cda-diag-mysql`（exited）与两个具名遗留卷按批准保留。
- **印证 Step 2 的那条发现**：guest 内 `df /mnt/docker-desktop-disk` used **8.4 GiB→7.4 GiB**，而宿主
  `docker_data.vhdx` 分配量 **22,901.00 MiB 逐 MiB 未变** → 回收只发生在 VM 内部，**没有落到 C 盘**。
- 删后健康：`cda-storage-mysql` / `cda-storage-minio` 均 Up (healthy)；
  `pytest tests/integration/test_asset_migrations_mysql.py -m storage_docker -q` → **4 passed in 150.67s**（rc=0）。
- 取证：`scratch/step1_precheck.ps1`、`scratch/step1_apply.ps1`、`scratch/step1_verify.ps1`，
  原始输出在 `scratch/step1-apply-20261206T151201Z/`（`pre.txt` / `apply.log` / `containers-before.txt` / `volumes-before.txt`）。

预检顺带拦下一个真问题（**与删除无关，但更严重**）：`cda-storage-mysql` 当时已停 **26 分钟**，且**不是**
“Docker Desktop 重启后的良性 `Exited (127)` 遗留”——`State.Error` 为 `OCI runtime create failed: ... error mounting
".../docker-desktop-bind-mounts/Ubuntu/3dc518…" to rootfs at "/docker-entrypoint-initdb.d/01-schemas.sql": not a directory`。
先查证再动手：`docker compose config` 指出源是仓库内 `docker/mysql/init/01-schemas.sql`（1,997 B）与
`10-apply-passwords.sh`（1,801 B），两者**均为普通文件、mtime 11-24、git 未标记删除或修改** → 宿主文件没丢，
是 Docker Desktop 的 bind-mount 暂存路径在 WSL VM 重启后把文件占位建成了目录；处置只用非破坏性
`docker start`（未 `rm`、未重建容器、未改 compose）→ running / healthy。**这里的 127 不是“命令找不到”，不能沿用旧记忆下结论。**

一笔未定界的账（不得计入本轮收益或损失）：C 盘空闲 35.20 → **34.24 GiB（−0.96 GiB）**。它**不是删除造成的**
——三个 vhdx 分配量合计仅 −4.9 MiB（Ubuntu 9,107.19→9,102.31、docker_data 不变、main 不变），
`scratch/` 也只从 2,014.85 涨到 2,031.89 MiB（+17 MiB，本轮新增取证文件与冷备份）。真正成因未查，
怀疑在 pagefile/系统缓存或 Docker Desktop 自身日志，需单独会话定界。

---

## 2026-12-07 P6（前端部分）：运行结果、实时控制台、报告分析与波形接线

范围只限 `web/`。本轮**未改动任何 `app/` 后端文件**，也未新建服务端接口：接通的都是已经存在的
真实端点（`GET …/runs/{id}`、`…/jobs/{job_id}`、`…/attempts/{id}/executions`、`…/executions/{id}/logs`、
`…/events`（SSE）、`…/events/page`、`…/manifests/{version}`、`…/manifests/{version}/stages/{stage}/artifacts/{name}`）。
接线前逐个核对了服务端契约：`app/api/v3/execution.py` 的事件路由接受 `after_seq`（并以 `Last-Event-ID` 兜底），
`app/api/v3/unified_runs.py::_download` 发出的 `X-Artifact-Checksum` / `X-Artifact-Version` 与
`app/storage/unified_artifacts.py::StagedArtifact.version == attempt.fence` 一致，
`app/workflow/unified/manifest.py` + `evidence.py` 的 schema v2 字段名（`expected_tests` / `counts` /
`tool_execution` / `input_receipt` / `tool_trace` / `frozen_runtime` / `signoff` / `simulation_pass` / `verdict`）
与前端类型一一对上——因此校验器不会把真实报告判成非法。

### 已完成（有自动化证据）

- **实时控制台**（`hooks/useRunEvents.ts`、`lib/runEvents.ts`、`components/reports/RunActivity.tsx`）：
  先用 `events/page` 补齐历史，再以同一游标开 SSE；命名事件帧（`event:`/`id:`/`data:`）逐帧解析，
  信封与 payload 不一致即拒；跨 UTF-8 分块与 CRLF 正确拼接，keepalive 不当事件；重复/乱序按 seq 去重排序；
  **seq 缺口 → 置 gap 标记、回落到事件页追赶并请求权威 run snapshot**；401/403/404 立即清空并停在
  Unavailable（不留轮询循环）；内存窗口固定 500 条；支持暂停/手动重连；路由或 run 切换即 abort 旧订阅。
  SSE 只在 `ACTIVE_RUNS`（QUEUED/RUNNING/CANCELING）打开——终态 run 即使缺 manifest 也只按 10s 轮询详情，
  不再形成“流一关就重连”的空转（新增回归锁定）。
- **执行日志面板**（`components/reports/ExecutionLogPanel.tsx`）：按 container execution 读日志并本地过滤，
  明确标注 `truncated` 为截断前缀、当前**没有增量 tail 接口**，不把它说成实时尾巴。
- **固定版本报告**（`lib/reportEvidence.ts`）：manifest 与阶段产物下载后**用 WebCrypto 重算 SHA-256 字节摘要**
  并与 pinned 引用比对（header 只是声明），版本/大小一并校验；schema v2 运行时强校验身份（run/scope/generation）、
  终态、引用一致性、失败阶段不得发布 DAG 输出、advanced 证据必须 `signoff: false` 且 `simulation_pass: false`；
  未知 schema 版本拒绝解释。下载改为流式限幅（`api/shared.ts::readBoundedBlob`：manifest 4 MiB、预览 16 MiB、
  产物 64 MiB、VCD 8 MiB），超限与取消都在读取过程中中断，不先整包进内存。
- **结构化用例**（`components/reports/TestcaseTable.tsx`）：只从**已校验字节摘要**的 `results.xml` 解析；
  拒绝 DTD/ENTITY；逐条 testcase 状态 + 每 suite 声明数与行级数交叉核对，与 manifest `counts` 不一致时
  `role="alert"` 且**不展示用例结论**；本地 50 条/页 + 状态/文本过滤；明示没有 assertion 级结果，
  诊断文本是不可信文本、不是 RTL 源码位置。
- **独立波形路由**：新增 `runs/:runId/waveforms/:stageId/:artifactName`（`pages/WaveformPage.tsx`），
  必须带合法 `?manifest=` 版本，先验摘要再 `parseVcd`；明示上限 8 MiB / 48 signals / 200 000 changes，
  **不是服务端索引浏览**，且游标时间只来自原始 VCD，不做 `failure_cycle → 时间` 的伪锚点。
- **报告列表与对比**：`ReportsList` 支持搜索/状态过滤/正反排序并明示“仅作用于已加载的 ≤100 条、不是完整历史索引”；
  新增 `ReportComparison` 只读对比两份 pinned manifest 的事实（含导出 JSON，`regression_verdict: null`），
  明确“可比性未认证，不推断改进或回归”。
- **原生证据展示**：advanced 阶段指标以表格列出并保留 `No signoff` / `Does not establish simulation PASS` 提示；
  Coverage/Mutation/Assertion 等未发布的维度一律显示 unavailable，缺失不等于 0。

### 门禁命令与结果（Windows PowerShell，`web/`）

- `npx tsc --noEmit -p tsconfig.json` → exit 0；`npx tsc --noEmit -p tsconfig.node.json` → exit 0
- `npx vitest run` → **Test Files 72 passed (72) · Tests 723 passed (723)**，exit 0（原始输出：`scratch/p6_vitest.txt`、`scratch/p6_vitest2.txt`）
- `npx vite build` → exit 0（`scratch/p6_build.txt`；chunk > 500 kB 警告为既有，非本轮引入）
- 本轮相关用例数：`lib/reportEvidence.test.ts` 16、`hooks/useRunEvents.test.ts` 9、`components/reports/ReportView.test.tsx` 7、
  `pages/WaveformPage.test.tsx` 4、`pages/WorkspaceFlow.test.tsx` 24（含新增 SSE 开关用例）、`api/enterprise.test.ts` 5。

新增/改动文件：`web/src/lib/reportEvidence.ts`、`web/src/lib/runEvents.ts`、`web/src/hooks/useRunEvents.ts`、
`web/src/components/reports/{RunActivity,ExecutionLogPanel,TestcaseTable,ReportComparison,ReportsList,ReportView}`、
`web/src/pages/{WaveformPage,WorkspaceFlow,DesignRunsPage}.tsx`、`web/src/api/{shared,enterprise,workspace}.ts`、
`web/src/styles.css`，以及测试用的 `web/src/test/reportFixtures.ts`（夹具摘要由真实字节算）、
`web/src/test/node-shim.d.ts`（沿用 `lib/node-fs-shim.d.ts` 约定：项目不装 `@types/node`，只声明夹具用到的
`node:buffer` / `node:crypto` 最小面）。

> 说明（避免被误读成误删）：`web/src/hooks/useRunEvents.ts` 在 HEAD 里是 v2 期的 200 行实现，导出的却是
> `{ latestSeq, connected, degraded, finished, error, refresh }` 这套契约，其消费方（旧 RunDetailPage / Console 页面）
> 已在 v3 双画布改造中删除，因此本轮 `git diff` 会显示整段旧实现被替换。新实现覆盖同等语义并额外加上
> **事件缺口 → 权威 snapshot 重取** 与 **撤权即停止轮询**；旧实现“单帧损坏不终止整条流”的容错改为
> “该流中止 + 从最后完整 seq 走事件页补齐”，因为服务端 keepalive 是纯注释帧（`app/events/store.py::format_keepalive`
> 返回 `": keepalive\n\n"`），带 `data:` 的帧必须能通过校验才算可信事件，跳帧解释比静默吞掉更保守。

### 未完成 / 阻塞（不得计为 P6 通过）

- **服务端缺口，前端只能显式标注不可用**：统一 reports 全量分页（现仅 `?limit=100`）、任意 Run 比较端点、
  Agent trace / patch 审批与再验证、Coverage / Mutation / Formal / Synthesis 的结构化子资源、
  大波形服务端索引与窗口采样、活动通知持久化。计划里的这些接口目前**没有服务端实现**，本轮没有伪造。
- **未做实机浏览器验收**：本轮没有起 `uvicorn` + `vite dev` 对活栈点击，验证只有 typecheck / Vitest / build。
  事件流、摘要不符、下载取消这些行为目前只是 jsdom 级证据，需另开一轮浏览器验收补真实链路证据。
- P5 仍停在 P5a（迁移 + 领域模型），审批服务、子 Run 生成、前端 Patch Review 未接；本会话未继续 P5。
- P4 既有 BLOCKED（Formal/Synthesis/Netlist/OpenROAD/商业仿真、未接生产库、23 组需求 pending）不因前端新增视图而改变。

## 2026-12-07 P6（服务端只读侧）：报告全量分页、跨代次比较、结构化子资源、VCD 服务端索引

接续上一节列出的服务端缺口，本轮只做**只读侧**四项，不碰 P5 执行器。所有结论仍只来自工具真实产物
字节（`results.xml`、Verilator `fifo_dump.vcd`、`sby` 的 `status`/engine log、`yosys` 的 stat/netlist），
未接入的维度一律显式 `NOT_SUPPORTED` / `NOT_PUBLISHED`，不以 Run 状态或退出码推断，形式/综合结论
不冒充仿真 PASS（红线 1、8、9）。

### 已完成

- **服务端 VCD 索引与时间窗采样**（新增 `app/tools/eda/vcd_index.py`）：`index_waveform()` 解析真实
  Verilator 输出（`$version`/`$scope` 多行块、单比特值无空格），产出层级信号路径、change 计数、
  首末时间与 `time_unit_fs`；`sample_waveform()` 在服务端按 `[start, end]` + 指定信号 + `max_points`
  预算降采样，并同时返回被舍弃的总点数（`total_points > len(points)` 明确说明这是抽样，不假装完整）。
  以仓库真实夹具 `tests/fixtures/vcd/verilator-5.050/fifo_dump.vcd` 校准。
- **原生报告结构化投影**（新增 `app/workflow/unified/reports.py`）：testcases 只从**已按登记摘要复验**的
  `results.xml` 逐条投影，并与清单 `counts` 交叉核对，不符即 `ArtifactIntegrityError`；formal 读 `sby`
  的 status + engine 日志并强制 `signoff: false` / `simulation_pass: false`；synthesis 用
  `yosys.verify_synthesis_outputs()` 复算 cell / cell_types 后与登记指标比对，不符即断链。
  Coverage / Mutation 未接 P8 报告链路，只回答可用性与原因，不给数字。
- **reports 游标分页与服务端过滤**（`app/workflow/unified/runs.py::list_reports`）：`(created_at, run_id)`
  keyset 翻页，state / design_id / workflow_id / 关键字过滤全部落在 SQL，不再靠 `?limit=100` 截断后
  前端本地筛；`_like()` 转义 `\ % _`，防止搜索串退化成全表匹配；只列 `_PUBLISHED` 口径的 Run
  （清单指针 + 账本代次/状态/ref 全等，或追加账本之前的 legacy PASSED）。
- **任意两个已发布代次的比较**：`UnifiedReportService.compare()` 支持跨 Run/跨代次，逐字段产出
  `SAME / DIFFERENT / MISSING`（缺项记 MISSING，不填 0），并固定 `comparability_certified: false`、
  `regression_verdict: null` —— 只陈述事实差异，不推断改进或回归。
- **薄控制器**（新增 `app/api/v3/unified_reports.py::register_unified_report_routes`，在 `app/api/v3/app.py` 装配）：10 个 GET 路由
  （列表、详情、比较、testcases / formal / synthesis / coverage / mutation、波形索引与窗口）。列表用
  `Action.VIEW_EXECUTION`，子资源额外要求 `Action.DOWNLOAD_ARTIFACT`（`target_type=run_evidence`）；
  分页游标复用 IDE 的 HMAC `CursorCodec` 并绑定 scope/actor/resource/filter/sort，
  **缺 `IDE_CURSOR_KEY` 直接 `ConfigurationError` fail-closed**，不退化成明文游标。

### 本轮发现并修掉的真缺陷

- `list_reports` 原先把游标谓词一并拼进 `COUNT(*)`，导致**翻页越翻 `total` 越小**：真库实测第 4 页
  返回 `total=1`，而过滤命中量是 7，调用方无法据此判断总量与漏页。已把「过滤条件」与「游标条件」
  拆开，`total` 只反映过滤命中；集成测用 `walk()` 逐页收集 `total` 并断言 `== {7}` 锁死该不变量。
  这是实现对齐契约，不是改测试迁就实现。

### 门禁命令与结果（WSL，Python `/home/aw/.venvs/cda/bin/python`，离线依赖）

| 命令 | 真实结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider` | **2591 passed**，85.71s | 本轮终端输出 |
| `python -m pytest tests/unit/test_unified_reports.py tests/unit/test_vcd_index.py tests/unit/test_results_xml.py -q` | **80 passed**，15.84s（报告服务 + VCD 索引 65，`results.xml` 解析 15） | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_unified_reports_mysql.py -q -m storage_docker -p no:cacheprovider` | **7 passed**，33.64s；一次性 `mysql:8.4` + MinIO 容器，随机凭据，读真桶字节 | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_run_input_pin_mysql.py tests/integration/test_unified_published_dispatch_mysql.py tests/integration/test_unified_reports_mysql.py tests/integration/test_verification_tasks_mysql.py -q -m storage_docker --junitxml=scratch/p6-it-runs.xml` | **30 passed**，112.89s（覆盖 `runs.py` 改动的回归面） | `scratch/p6-it-runs.xml` |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_verification_plan_mysql.py tests/integration/test_workflow_canvas_mysql.py tests/integration/test_ide_design_api_mysql.py -q -m storage_docker --junitxml=scratch/p6-it-api.xml` | **46 passed**，206.58s | `scratch/p6-it-api.xml` |
| `CDA_STRICT_CI=1 CDA_STORAGE_IT=1 python -m pytest tests/integration/test_storage_docker.py tests/integration/test_run_store_mysql.py tests/integration/test_storage_isolation.py -q -p no:cacheprovider` | **6 passed**，6.17s；这是 `make test-mysql` 的等价展开（本次 WSL 登录 shell 里 `make` 不在 PATH，未改 PATH 与 Makefile） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**；本轮修掉 1 处 import 乱序、1 处 121 列超长行、1 处未使用导入、1 处 `UP012` | 本轮终端输出 |

新增文件：`app/tools/eda/vcd_index.py`、`app/workflow/unified/reports.py`、`app/api/v3/unified_reports.py`、
`tests/unit/test_unified_reports.py`、`tests/unit/test_vcd_index.py`、`tests/integration/test_unified_reports_mysql.py`；
改动文件：`app/workflow/unified/runs.py`（`list_reports` 分页/过滤/total 口径）、`app/api/v3/app.py`（路由装配）。
未改动实时库、桶、用户账号与既有迁移 DDL；工作区里其他会话遗留的未提交修改保持原状，不归为本轮。

### 未完成 / 不得计为 P6 通过

- **活动通知持久化**：服务端仍无通知存储与路由，前端只能靠 SSE + 事件页重放拼接。计划项未实施。
- **Agent trace / patch 审批与再验证**：依赖 P5 执行器（P5 仍停在 P5a），本轮未动。
- **前端尚未接入本轮新端点**：`web/src/api/` 里没有任何 `/reports` 客户端，`ReportsList` 仍是
  「仅作用于已加载的 ≤100 条」的本地过滤。服务端能力已就位，接线与实机浏览器验收是下一轮。
- **Coverage / Mutation 的结构化投影**：本轮只落可用性口径与原因；真实 `coverage.dat` 与变异报告的
  结构化解析属 P8 范围，未接，因此报告页不会显示任何覆盖率或变异数字。
- 集成测的清单是**测试用生产模型写入的合法清单**（真桶 staging + 真账本行），不是真实 Agent 执行产生的
  Run；它证明读路径、摘要复验与断链行为，**不证明执行链路端到端**，也不构成任何仿真 PASS 证据。
- **全套门禁未跑**：本轮只跑 `tests/unit` 全量、ruff 与报告相关的 MySQL 集成分片；
  `make verify`（真 Verilator/Cocotb 链路 + p55 确定性门禁）与 `make strict`（`tests -W error` 全量）
  本轮未执行，不得被本节记录成已通过。
- P4 既有 BLOCKED（Formal/Synthesis/Netlist/OpenROAD/商业仿真工具链、未接生产库、23 组需求 pending）
  不因新增只读端点而改变。

## 2026-12-07 P5b（服务端补丁审批 + Re-verification 闭环）：登记、CAS 审批、派生子 Run、谱系

接续 P5a（unified_17 迁移 + 领域模型），本轮做**服务端审批与子 Run 闭环**：失败 Run 上登记
RTL 补丁提案 → 批准/拒绝（CAS + 幂等 + 批准前复验）→ 批准后 reverify 派生新 Revision + 新 Plan +
子 Run，谱系落库。不做前端 Patch Review、不做 P5c Agent 执行器本体。父 Run 的 FAILED 结论永不
改写（红线 1/9）；补丁只允许动 RTL，测试与 Reference Model 的 protected digest 在登记时从真实
文件摘要算出、批准时复验，不等即提案失效（红线 4）；DB 锁内不访问 MinIO。

### 已完成

- **PatchStore**（`app/verification/patch_store.py`）：三表读写。库级一致性兜底：
  `UNIQUE(proposal_id, action, request_digest)` 保证审批重放不产生第二行决定；
  `run_lineage.child_run_id` 唯一 + `UNIQUE(parent_run_id, proposal_id, reverify_operation)`
  保证「同一提案重复点 Re-verify 只拿到同一个子 Run」由库约束而非应用层记忆。
- **PatchService**（`app/verification/patch_service.py`）：
  - `register`：只接受真实 FAILED Run 的失败 stage；提案文件必须存在于 base Revision 且字节
    确有变化；无字节变化 / 幽灵路径 / 空提案 / 错 stage / Agent 关闭却声明 LLM 调用一律拒绝。
    proposal_id 由内容身份派生，同内容重放返回同一提案（`created=False`）。
  - `approve` / `reject`：`decision_version` CAS；同请求（同 request_digest）重放返回同一
    decision_id；批准前复验 base pin 未漂移（`BASE_PIN_DRIFT`）、protected 未变
    （`PROTECTED_INPUT_CHANGED`）、Revision 未被替换（`REVISION_REPLACED`）、父 Run 未取消
    （`RUN_CANCELED`）；默认最多 3 个修复世代（`GENERATION_LIMIT`）与 LLM 调用预算
    （`BUDGET_EXCEEDED`）在登记与批准两侧都校验。
  - `reverify`：仅 APPROVED 提案可派生；`commit_derived` 走真实草稿 CAS 提交新 Revision
    （不动用户草稿、head 前进即失效）；派生 Plan 后 `ManagedRunSubmission.submit` 提交子 Run，
    同 operation 中断重放收敛到同一子 Run（`reused=True`）。
- **9 个 v3 端点**（`app/api/v3/unified_patches.py`，`app/api/v3/app.py` 装配）：
  `GET .../runs/{id}/agent-trace`、`GET .../patches`、`GET .../patches/{pid}`、
  `GET .../patches/{pid}/patch|trace|diff`（字节下载，摘要复验）、
  `POST .../patches/{pid}/approve|reject`、`POST .../runs/{id}/reverify`。
  审批走新增 `Action.REVIEW_PATCH`（DEVELOPER，入 AUDITED_ACTIONS）+ CSRF +
  `require_executable_workspace`；控制器只做参数校验与转发，业务全在服务层。
- **契约演进两处（均向后兼容，历史行原样可读）**：
  - `VerificationPlanBody` 增服务端派生来源标记 `derived_from`（如 `reverify:<operation>`）：
    Plan 表有 `UNIQUE(task_id, checksum)`、旁表 `UNIQUE(plan_version_id)`，「同配置、不同基准
    Revision」的派生必须靠正文差异合法成新版本。None 时从 `payload()` 剔除，历史 body_json
    无该键 → checksum 不变；`SkipJsonSchema` 隐藏该字段，旧 OpenAPI 契约摘要原样保留
    （`legacy_hashes_immutable` 基线不改一字）。同配置＋同 operation 的重放命中内容去重拿回
    同一版本；不同提案的派生各自成版。
  - `patch_models._artifact_identity` 排除 `version`：ArtifactStore 同内容重写会分配
    version+1（duplicate_of），若身份含 version 则登记幂等失效。内容身份只取
    run_id/name/filename/checksum/size_bytes/media_type/kind。

### 本轮发现并修掉的真缺陷

- **登记幂等失效**：`_artifact_identity` 原含 artifact version，同内容重放因 version+1 得到
  新 proposal_id。修为内容身份排除 version，集成测断言重放 `created=False` 且 id 不变。
- **同配置派生撞库唯一键**：reverify 复制父 Plan 正文 append 时撞
  `verification_plan_content UNIQUE(task_id, checksum)`（1062）。曾尝试 `deduplicate=False`
  绕过去——绕不过 DB 唯一键，已回退该参数；正解是上面的 `derived_from` 正文差异，
  幂等语义仍由内容去重承担，没有放宽任何约束。

### 门禁命令与结果（WSL，`.venv/bin/python`，ruff 走 `uv tool run --offline`）

| 命令 | 真实结果 | 证据 |
|---|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** | `scratch/p5b_final.log` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider` | **2592 passed**，118.81s（含 `test_patch_models.py` 25 个；`test_ide_baseline` 旧契约摘要基线原样通过） | `scratch/p5b_final.log` |
| `CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql.py -q -p no:cacheprovider` | **9 passed**，41.98s；一次性真 `mysql:8.4` + MinIO 容器，非 skip/deselect | `scratch/p5b_final.log` |

集成测 9 个用例（`tests/integration/test_patch_lineage_mysql.py`，真 MySQL+MinIO 全链路装配）：
全链路（登记→内容幂等→批准→请求重放同 decision→重复批准 STATE_NOT_APPROVABLE→reverify→
草稿不动/head 前进→父 Run FAILED 保留→reverify 重放 reused→谱系 1 行）、并发双批准单赢家
（threading.Barrier）、取消后迟到批准拒绝、head 前进拒绝批准、protected 篡改失效、
世代上限与 LLM 预算、伪造/空登记拒绝、reverify 前置与 CAS_MISMATCH、scope 隔离。

新增文件：`app/verification/patch_store.py`、`app/verification/patch_service.py`、
`app/api/v3/unified_patches.py`、`tests/integration/test_patch_lineage_mysql.py`；
改动文件：`app/verification/patch_models.py`、`app/verification/task_models.py`、
`app/api/v3/app.py`（装配）、`app/api/v3/schemas.py`、鉴权 Action 表。
未改动既有迁移 DDL、实时库、桶与用户草稿。

### 未完成 / 不得计为 P5 通过

- **P5c Agent 执行器本体未做**：登记的提案来自服务层 API（测试/调用方提供补丁字节），
  没有真实 LLM Debug 循环产生提案；Model/Account 接入未动。
- **前端 Patch Review 未接**：`web/src` 无 patches 客户端与审批 UI，端点只有 HTTP 层证据。
- **identity2 的子 Run 不可提交**：`require_legacy_draft_authority` 对 identity2 fail-closed，
  派生子 Run 目前只覆盖 legacy 草稿权威路径；这是既有边界，本轮未扩。
- **EXPIRED 状态无 TTL**：提案过期依赖审批时复验失败推进，没有后台过期任务。
- 集成测的 FAILED Run 是**测试用生产模型写入的合法清单**（真桶 Manifest + 真账本行 + stage
  UPDATE），不是真实 Agent/EDA 执行产生的失败；它证明审批、谱系与幂等契约，
  **不证明 Debug 执行链路端到端**，不构成任何仿真 PASS/FAIL 证据。
- `make verify` / `make strict` 本轮未执行，不得被本节记录成已通过。
- P4 既有 BLOCKED 不因新增审批端点而改变。

## 2026-12-07 P5c：统一 Run 持久 Debug 执行器与 replay＋真实仿真验收

状态：本轮服务端执行器子任务及下列门禁完成，**整个 P5 仍在实施中**。本节接续并更新上节“执行器未做”的历史状态；不把 replay 当 live，不把本地 Runtime 测试脚手架当受管容器端到端。计划文件未修改，工作区既有未提交修改保留，无 commit/push、无外网模型请求、无实时库/桶迁移。

### 实现与保护边界

- 追加 `unified_17b_debug_execution` / `platform_debug_executions`，既有 `unified_17` 不改。`DebugExecutionStore` 为每个父 Run 保存唯一预算、模型 pin、业务 checkpoint、租约与 fence；换 actor/stage 不得重置调用数。租约比较/续租使用 MySQL `UTC_TIMESTAMP(6)`，不依赖 API 主机时钟。
- 调用前持久预扣并保存 pending prompt；未知中断不退款，恢复记 `INTERRUPTED_UNKNOWN`。响应落地后从 apply 恢复，不重复调用模型；并发 claim 单赢家，取消/失租后的迟到提案被 fence 拒绝。提案插入与执行态 `PROPOSED` 在同一事务提交，注入故障时整体回滚。
- `app/agent/unified_debug.py`：Main Graph＋Verification/Debug/RTL Design 子图，由 `collect/infer/apply/register` 业务 phase 重建入口；State 只放小状态及 ArtifactRef。**不是 LangGraph 原生 checkpointer saver**。
- `DebugService`：只接受冻结 Plan 启用 Agent、已发布原生 XML 的 FAILED 仿真阶段；复核 testcase 数量与发布计数，读取冻结源码、工具日志截取和可选 VCD 末尾 10% 有界窗口。窗口不声称是首个失败时刻；源码超过 192 KiB 或整体上下文超过 300000 字符直接拒绝，不静默截断源码。
- 模型仅能返回 Pydantic `DebugOutput`：实际证据 checksum、理由和最多 6 个精确 SEARCH/REPLACE，双向计行最多 40 行。只改允许的 `.sv/.v`，不改 protected 文件、端口或参数；宏/include/多模块保守拒绝，`default_nettype/timescale` 必须保持不变。结构错误有限重试，禁止模型命令或自报仿真 PASS；父 Revision/FAILED 清单不变。
- Provider/Settings 惰性装配；冻结 mode/model/provider revision/config digest/max calls，恢复配置漂移拒绝；replay 不读 Provider 数据库。调用预算取 Plan 调用数、迭代数与模型限额的最小值。
- 5 个 v3 端点：`POST .../runs/{id}/debug` 建账（202 **不表示后台执行**）、`POST .../debug/resume` 同步续跑、`POST .../debug/cancel`、`GET .../debug`、`GET .../debug/trace`。写侧沿用权限、可执行工作区与 CSRF；Trace 额外检查下载权限。单服务实例最多 2 个同步执行，满额立即拒绝；取消阻止迟到提交，不宣称立即中止在途模型 HTTP 调用。
- Trace 包含预算、模型模式与 prompt/response/context/candidate 引用，始终 `simulation_verdict: null`、`requires_approval: true`；批准后复用 P5b 新 Revision/Plan/子 Run 链，不直接改父 Run 结论。

### 本轮修复与回归

- 修正模型装配误读 `ResourceScope.tenant_id`，改为真实字段 `tenant`；新增离线解析与 Provider revision 竞态测试。
- 修正 `PatchStore.attempt_belongs` 对 stage-job 表不存在字段的引用，改为联合 Attempt 与统一 attempt lease 校验 scope/run/stage/job/fence；四样本真实 claim 正例与随机伪 attempt 负例均通过。
- 真 MySQL/MinIO 契约覆盖：预算持久/换 actor 不重置、claim 竞争、取消迟到、事务原子回滚、摘要损坏、租约到期换 fence、未知调用恢复、不合法模型输出耗尽预算、调用中取消、模型配置漂移、缺原生 XML 不建账且不解析/调用模型。
- API 单测覆盖 start 不执行、显式 resume/cancel/get/trace、VIEWER 拒写、跨 scope/缺 Run 不进入服务、Cookie CSRF、拒绝任意 command 字段。

### 实际门禁

Python/Ruff 命令通过 `wsl -d Ubuntu --` 执行，Python 为项目 `.venv/bin/python`；Git 检查在 Windows 执行。存储测试显式 `CDA_STORAGE_IT=1`，隔离 MySQL/MinIO 按模块顺序使用，非 skip/deselect。

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5c-unit-01.xml` | **2625 passed**，96.61s | `scratch/p5c-unit-01.xml` |
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_debug_execution_mysql.py tests/integration/test_patch_lineage_mysql.py -q -x -p no:cacheprovider --junitxml=scratch/p5c-second.xml --basetemp=scratch/p5c-it-20261207-02` | **22 passed**，375.60s；P5c 13 项（含四样本）＋P5b 9 项 | `scratch/p5c-second.xml` |
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/unit/test_unified_debug.py tests/unit/test_unified_debug_api.py tests/integration/test_debug_execution_mysql.py::test_missing_native_xml_cannot_start_or_resolve_model -q -p no:cacheprovider --junitxml=scratch/p5c-guards-final.xml --basetemp=scratch/p5c-it-20261207-03` | **34 passed**，44.03s；33 项单测复跑＋新增 1 项真存储拒绝用例，不与前两行简单累加 | `scratch/p5c-guards-final.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- PROGRESS.md app/agent app/verification app/api/v3 app/persistence tests/unit/test_unified_debug.py tests/unit/test_unified_debug_api.py tests/integration/test_debug_execution_mysql.py tests/integration/test_patch_lineage_mysql.py` | **PASS**；保留 LF/CRLF 提示，未改 Git 配置；未跟踪文件由 Ruff/pytest 加载验证 | 本轮终端输出 |

合计覆盖 23 个不同的相关集成用例（P5c 14＋P5b 9），不是全量 integration suite。

### 四个 FIFO 缺陷的本次原生 XML

计数格式为 tests/failures/skipped，seed 与 cocotb_seed 都为 7。每例均由本次 `CocotbRunner` 真实运行，模型响应为 `manual-test-fixture` Recording，经 `ReplayClient` 上下文指纹匹配回放；每例消耗 1 次持久预算。off-by-one 还注入“响应已落地后宕机”，重建服务后不再回放。审批由集成测试调用生产审批服务，不是浏览器人工点击验收。

| 缺陷 | 父 Run 原生失败 | 子 Run 原生结果 | evidence.json 目录（位于 `scratch/p5c-it-20261207-02/`） |
|---|---|---|---|
| `bug_full_off_by_one.sv` | **7/4/0** | **7/0/0** | `test_four_fifo_bugs_replay_app0/` |
| `bug_fwft_dout.sv` | **7/6/0** | **7/0/0** | `test_four_fifo_bugs_replay_app1/` |
| `bug_write_when_full.sv` | **7/3/0** | **7/0/0** | `test_four_fifo_bugs_replay_app2/` |
| `bug_reset_keeps_dout.sv` | **7/5/0** | **7/0/0** | `test_four_fifo_bugs_replay_app3/` |

各 `evidence.json` 保存父/子 Run ID、proposal ID、原生 XML 绝对路径及 protected digest。对应成功 XML 仍保留在：
- `scratch/run-20261207T082718Z-8752024278b04d67826bf154d88e507f/results.xml`
- `scratch/run-20261207T082826Z-0ddf1fd42bed4404a65af386a40ed25a/results.xml`
- `scratch/run-20261207T082938Z-ae472434a4934b09972fc140d9ad35e9/results.xml`
- `scratch/run-20261207T083051Z-f33b4379a1f3462b881ce1de85bf1746/results.xml`

四例运行前后及派生子 Plan 的验证资产均相同，protected digest 为 `sha256:d1b71ff38b0c2370cb919df2475e93926855136f391eb30cb21e703498b0ac9c`。测试与 Reference Model 未改；父 FAILED/Manifest 原样保留，失败 XML 没有被成功 XML 覆盖。

**执行边界**：调度、claim、Attempt、Manifest、提案、审批和派生走生产服务＋真存储；EDA 在 WSL 本地执行，`isolation: none`。Runtime 发布边界由测试脚手架接入，`container_execution_id` 仅为测试关联 ID；没有验证受管容器生命周期或远程执行身份，不得计为生产 Runtime 端到端。隔离库/桶不作为持久生产历史，验收索引及本地 XML 留存在上述 scratch 路径。

### 失败留痕与后续范围

- 首轮集成 **4 passed / 1 failed**：测试调用 `debug_prompt` 漏了必填 `feedback`，发生在真实父 Run 失败仿真之后、模型回放之前；补上空反馈后第二轮 22 项通过。首轮证据保留于 `scratch/p5c-first.xml`。
- API 首轮 **9 passed / 3 failed**：测试把 Pydantic Identity 当 dataclass 使用 `replace`，改为 `model_copy`；后续 12 项及本次全量单测通过。末轮 Ruff 发现该行超长，拆行后再次通过并复跑 33 项单测。未放宽仿真、权限或预算断言。
- 仍未完成：前端 Patch Review/Model Account 产品入口、identity2 子 Run 派生、自动后台 Debug Worker 与完整 DAG 失败分支/循环控制、生产受管 Runtime 的四样本闭环、live 模型可用性与至少一次 live 修复独立验收。
- 当前模型上下文未接自然语言需求/Specification；只接受有原生 XML 的仿真失败，不接受 lint/formal 等失败替代。`BLOCKED` 仅有模型状态定义，非 LLM 异常尚未统一转换为持久阻塞原因；异常释放租约保留 checkpoint 供显式续跑。
- 未执行本轮浏览器、前端门禁、`make verify`/`make strict`、生产备份恢复或商业 EDA；本轮只改后端。P4 既有 BLOCKED、P5b 的提案 TTL 与 identity2 边界不因本节通过而解除。

## 2026-12-07 P5d：identity2 子 Run 派生与可恢复绑定

状态：服务端补丁派生子任务完成并通过真存储集成；**整个 P5 仍在实施中**，接续 P5b/P5c，不改写其历史边界。下列数字读回自同日证据文件，计数为 tests/failures/skipped。

### 实现与保护边界

- 审批通过后按 identity2 规则派生独立子 Run：新 Revision / 新 Plan / 子 Run 分别绑定，验证资产与设计草稿保留（`test_identity2_child_preserves_assets_and_drafts`）。
- 派生分段可恢复，`append_plan` / `pin_plan` / `submit` / `insert_lineage` 四个中断点任一崩溃后重跑幂等收敛，不重复建 Revision/Plan，也不留下已提交但未登记的孤儿子 Run（`test_reverify_recovers_partial_derivation[*]`、`test_cancel_does_not_orphan_submitted_child_before_lineage`）。
- 并发审批单赢家、取消后迟到审批拒绝、head 前进后拒批、protected 绑定篡改拒批、伪造/空补丁拒登、reverify 必须先审批且走 CAS、跨 scope 隔离；generation 与调用预算来自 Plan，不由运行时改写。
- 父 FAILED Run 与原 Manifest 不因子 Run PASS 被改写，父结论仍为失败。

### 实际门禁（真 MySQL/MinIO，`CDA_STORAGE_IT=1`）

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql -q -p no:cacheprovider --junitxml=scratch/p5d-identity-04.xml` | **21 passed / 0 failed / 0 skipped**，197.013s | `scratch/p5d-identity-04.xml` |

**边界**：LLM 为 replay Recording、EDA 在 WSL 本地 `isolation: none`，非受管容器、非 live；审批由集成测试直调生产审批服务，不是浏览器人工点击。

## 2026-12-07 P5e：后台 Debug Worker、取消、审批 TTL 与逐节点权限

状态：后台执行与控制侧完成并通过真存储集成 + 后端全量单测；**整个 P5 仍在实施中**。

### 实现与保护边界

- 后台 Debug Worker 在 claim 前后**复核权限/主体/凭据**，异常持久化为 BLOCKED 而非假成功（`test_background_worker_rechecks_permissions_and_persists_blocked[before_claim/after_response]`）。
- 取消收口：取消 repair 保留失败 Manifest 与决策历史；debug/提案前取消父 Run 阻止迟到启动；派生中取消被拒且子 Run 可独立取消（`test_cancel_repair_preserves_failed_manifest_and_decisions`、`test_cancel_failed_run_before_debug_or_proposal_prevents_late_start`、`test_cancel_during_derivation_refuses_and_child_has_independent_cancel`）。
- 审批到期用数据库时钟比较，不依赖 API 主机时钟（`test_approval_deadline_uses_database_clock`）；等待中的提案被取消时关闭 debug，不调用模型/容器（`test_cancel_waiting_proposal_closes_debug_without_model_or_container`）。
- 服务失败（非法输出 / 调用中取消 / 模型配置漂移）一律不发布提案（`test_service_failures_never_publish_a_proposal[*]`）。
- 四个 FIFO 缺陷 replay 下重跑并派生子 Run 原生 XML 判定，与 P5c 同口径（`test_four_fifo_bugs_replay_approval_child_native_xml[*]`）。

### 实际门禁

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql tests/integration/test_debug_execution_mysql -q -p no:cacheprovider --junitxml=scratch/p5e-control-it-01.xml` | **45 passed / 0 failed / 0 skipped**，591.153s（含四 FIFO replay 原生 XML） | `scratch/p5e-control-it-01.xml` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5e-unit-all-02.xml` | **2638 passed / 0 failed / 0 skipped**，107.455s | `scratch/p5e-unit-all-02.xml` |

**边界**：replay + `isolation: none`，非受管 Runtime 生命周期、非 live；`container_execution_id` 仅为测试关联 ID。完整画布 DAG 的 WAITING_APPROVAL / on_failure 循环调度**尚未在统一执行侧实现**（见 P5 收尾与 p5-control）。

## 2026-12-07 P5f：Patch 后端 HTTP 与前端产品接线

状态：Patch/Debug HTTP、前端 Patch Review / Trace / 父子 Run / Model-Account 入口完成；本会话复跑确认前端 84/755、后端 2654、typecheck/build/Ruff，57 项 HTTP 与 P5d/P5e 数字同日证据文件经 `Get-ChildItem` + 逐文件读回核实存在。整个 P5 仍在实施中。

### 实现与保护边界

- 后端 v3 HTTP：提案元数据派生字段不改持久对象、子 trace 校验归属、被拒决策保留机器码与权威版本（CAS 412 / RUN_CANCELED 409）、VIEWER 只读、下载需显式产物授权、跨 scope/缺失 Run 隐藏、Cookie 写操作要 CSRF、payload 拒绝模型命令字段（`test_unified_patches_api`）。
- 前端 `AgentRepairPanel`：三元并行读取 patch bundle / base Revision / unified diff，SHA-256 逐文件复算、4 MiB 上限，校验不过即「Content was not displayed」；逐文件 Review 且全文件字节核验后才允许 Approve；Approve 不自动 reverify，仅 approved 且无 lineage 才可创建验证子 Run；身份不符或下载 401/403/404 时隐藏内部缓存 RTL（`denied`）。
- `web/src/api/workspace.ts` 严格 parser：generation 1..3、lineage 父≠子、new_revision≠parent、protected 角色白名单且至少含 test/reference_model、path 不与 changed files 重叠、call_limit/calls 上下界、provider 字段形态、checkpoint phase 受限。

### 实际门禁

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `.venv/bin/python -m pytest tests/unit/test_unified_patches_api.py tests/unit/test_unified_debug_api.py tests/unit/test_patch_models.py -q -p no:cacheprovider --junitxml=scratch/p5f-api-unit-01.xml` | **57 passed / 0 failed / 0 skipped**，30.567s | `scratch/p5f-api-unit-01.xml` |
| `npm run test -- <Patch Review / 模型解析等 5 文件> --reporter=json`（本会话复跑） | **84 passed / 0 failed**，success=true | `scratch/p5f-ui-unit-04.json` |
| `npm run test -- --reporter=json`（前端全量，本会话复跑） | **755 passed / 0 failed**（73 文件），success=true | `scratch/p5f-ui-all-01.json` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5f-unit-all-01.xml`（本会话复跑） | **2654 passed / 0 failed / 0 skipped**，104.277s | `scratch/p5f-unit-all-01.xml` |
| `tsc --noEmit` / `vite build` / `ruff check app tests` | 均通过（build exit 0，Ruff All checks passed） | 本轮终端输出 |

**边界**：HTTP/Vitest 夹具不是仿真，PASS 判定仍只认 `results.xml`；Monaco Diff 在 jsdom 下走受控降级（`import.meta.env.MODE !== "test"` 才启用真实编辑器），**未做真实浏览器交互验收**；replay 不当 live。

## 2026-12-07 P5 收尾：仍未完成项与外部阻塞

- **完整画布 DAG（p5-control）**：`app/workflow/unified/models.py` 的 `StageKind` 无 AGENT_DEBUG/RTL_PATCH/REVERIFICATION/ANALYSIS，`StageState` 无 WAITING_APPROVAL；`published.py` 的 `ORCHESTRATION_KINDS` 在 compile 阶段拒绝编排节点；`state.advance()` 只处理数据边、不处理 control_edges。这是**有意的架构边界**：P5 的「工作流 Debug、等待审批、取消、后台续跑」由服务链 + 独立子 Run 实现（`Orchestrator.request_cancellation`、PatchStore 审批 CAS+TTL、后台 Debug Worker claim 前后权限复核、`app/agent/unified_debug.py` checkpoint 恢复），均有 P5c/P5d/P5e 真存储集成证据；不得靠放宽/删除 `published.py` 的编排拒绝来「完成」DAG。统一执行器原生 DAG 失败回环调度属计划 P6+ 独立设计（见 `docs/decisions.md` DP-1），**不在 P5 范围，也不算 P5 缺陷**。
- **受管 Runtime / live / 浏览器（p5-accept）**：本轮回归门禁全绿（后端 unit 2654、前端 755、typecheck/build/Ruff）。三类外部端到端逐条区分：**live 修复闭环已于 2026-12-08 用真实 `LLM_MODE=live` 跑通两例并归档**（见下文「P5-live」小节）；**受管 Runtime 端到端已于 2026-12-08 用一次性隔离栈 + `EDA_ISOLATION=docker` 受管容器跑通四 FIFO（父子均带真实 `container_execution_id`，见下文「MR-4」小节）**；`BLOCKER-015` 的 live、受管 Runtime、真实浏览器三项据此全部解除（浏览器见下文「P5b」小节：真实浏览器 `xtp111` 走通 Review→Approve→子 Run（真实受管容器 PASSED 7/0/0）→下载重算 checksum，并经 MinIO 直接重算独立取证），补丁均为金样登记非 live 推理、浏览器本轮单样本，不以 replay/本地脚手架顶替。

## 2026-12-08 P5-live：真实 `LLM_MODE=live` 修复闭环单独验收

状态：计划 P5 集成条款要求的「至少一次 live 修复单独验收」完成——两例 FIFO 缺陷用真实模型推理跑通 Debug→提案→审批→子 Run→原生 XML 全链，**live 部分解除**（受管 Runtime / 浏览器仍记 `BLOCKER-015`）。整个 P5 仍在实施中。

### 前置探测（只读、不回显密钥，`scratch/tools/p5_live_probe.py`）

- 本机 `~/.config/chipdesign-agent/env.qianwen`（`deepseek-v4.1-flash` @ `https://maas.qianwenaiapi.com`）与 `env.qwen`（`qwen4-max` @ `https://dashscope.aliyuncs.com`）均含非空 `LLM_API_KEY`（len=116），文件默认 `LLM_MODE=record`。
- 关键更正：配置里的 `LLM_BASE_URL` 缺 OpenAI 兼容前缀 `/compatible-mode/v1`；生产 `HttpChatClient` 直接追加 `/chat/completions` 会命中错误路径（`dashscope` 报 TLS EOF、根路径异常）。补上前缀后单发 `/chat/completions` 冒烟（`scratch/tools/p5_live_smoke.py`）返回 `{"ok":true}`，证明 live 端到端可用。
- 本机 DNS 间歇 `EAI_AGAIN`：`maas.qianwenaiapi.com` 时通时不通，一次闭环里会出现多次 `LLM_UNAVAILABLE`，靠反馈重试才拿到有效响应。

### 实现与保护边界

- 复用生产 `DebugService`/`PatchService` + 一次性真 MySQL/MinIO（`isolated_unified_storage`，`--pull=never`）+ 宿主真 Verilator 5.050/Cocotb（`isolation: none`）；与 replay 用例唯一区别是把 `resolve_debug_model` 的 env 换成真实 `LLM_MODE=live`（`providers=None, settings=None` 走 env 而非库），模型输出为真实推理。
- 修复预算由 replay 的 2 回合提到 4 回合（`AgentRepairPolicy(max_iterations=4, llm_calls_budget=4)`），仅为容纳 DNS 重试；世代上限仍守 2、`requires_approval` 不变、不改测试/Reference Model（`assets_unchanged=true`）。
- 诚实归档：`trace` 每个 call 的 `mode` 必须为 `live`（两例均满足），否则判非 live；父 FAILED Run 与原 Manifest 不因子 Run PASS 改写（`parent_manifest_unchanged=true`）；PASS 只认 child `results.xml` 真实计数。
- 脚本与证据：驱动 `scratch/tools/p5_live_e2e.py`，逐样本证据 `scratch/p5_live_evidence_<bug>.json`。

### 实际结果（真实执行读回，计数为 tests/failures/skipped）

| 样本 | 父仿真 | Debug | 子 Run 原生 XML | 结论 | 证据 |
|---|---|---|---|---|---|
| `bug_write_when_full.sv` | 7/3 FAILED | 2 次 live 调用（含 1 次 `LLM_UNAVAILABLE`）→ PROPOSED | 真 Verilator **7/0/0 PASS**，父 FAILED 不变、assets 未改 | **CLOSED_LIVE_PASS** | `scratch/p5_live_evidence_bug_write_when_full.sv.json` + child `run-20261208T015418Z-…/results.xml` |
| `bug_reset_keeps_dout.sv` | 7/5 FAILED | 4 次 live 调用（3 次 `LLM_UNAVAILABLE`）→ PROPOSED | 真 Verilator **7/0/0 PASS**，父 FAILED 不变、assets 未改 | **CLOSED_LIVE_PASS** | `scratch/p5_live_evidence_bug_reset_keeps_dout.sv.json` + child `run-20261208T015917Z-…/results.xml` |

另有两次诚实失败留证（不改判为通过）：`bug_write_when_full` 首次以 2 回合预算跑成 `EXHAUSTED/NO_PROPOSAL`；`bug_reset_keeps_dout` 首次 4 次调用全落 `LLM_UNAVAILABLE`（DNS 抖动）→ `NO_PROPOSAL`。

**边界**：四样本未全以 live 跑（`bug_full_off_by_one`/`bug_fwft_dout` 仍只有 replay 证据）；live 走本地 `isolation: none`，非受管容器 Runtime、非真实浏览器点击审批；`env.qwen`（dashscope）本机 TLS/DNS 不稳未纳入 PASS。

## 2026-12-08 MR-4：受管 Runtime 四样本端到端闭环（真实 docker 容器，非 `isolation: none`）

状态：`BLOCKER-015`「受管 Runtime 端到端」完成——四个固定 FIFO 缺陷样本各在一次性隔离栈内跑通「缺陷 RTL → 受管容器真实 FAILED → 登记补丁 → 审批 → reverify 派生子 Run → 受管容器真实 PASSED 7/0/0」，父子仿真均带**真实** `container_execution_id`。至此 `BLOCKER-015` 的 live 与受管 Runtime 两项解除，仅剩真实浏览器验收 OPEN。整个 P5 仍在实施中。

### 前置与栈装配（`scratch/tools/serve_unified_isolated.py --driver`）

- 依赖实测：WSL `docker 29.9.3`；镜像齐（`cda-eda:unified-scratch-yaml603`、`cda-eda:unified-frozen-fifo-v6`、`mysql:8.4`、`bitnamilegacy/minio`）；venv `/home/aw/.venvs/cda` 依赖 env-ok。
- 隔离栈：随机 `suffix` 起一次性 `cda-uni-mysql-<suffix>` + `cda-uni-minio-<suffix>`（`--pull=never`），平台库 `cda_unified_scratch_<suffix>`、桶 `cda-unified-scratch-<suffix>`（满足 `require_unified_scratch_configuration`），追加统一 DDL + 回填；实时 `cda_test`/`cda_main` 一个字节不碰。
- 受管执行：`build_unified_worker` 装配 `ManagedEDARuntime`+`ManagedDockerExecutor`（`HostSandboxController`），后台线程 `run_once→reconcile_pending` 自动派发 queued 阶段并真实 `docker create/start` 受管容器（`cda-eda@sha256:c6483fee…`，`--network=none --read-only --pids-limit=256 --user=1000:1000 --tmpfs=/tmp`，`python -m app.tools.eda.job_simulation --design fifo`）→ `StagePublicationStore.publish`（真 `container_execution_id`）→ `RunManifestStore.finalize`。

### 驱动与取证（`scratch/tools/mr_four_sample.py`）

- 复用生产 `Harness`（补丁链）+ `EDITS` 金样修复文本 + `assets()` protected 资产；把提交镜像换成真实受管 digest、作用域对齐 Worker 的 `local/default/dev`（否则 Worker 领不到）。
- 只 `submit` 后等终态，**不手工 dispatch**（后台 Worker 已 `reconcile_pending` 派发，重复 dispatch 会竞争并返回 False）；读取走 `RunManifestStore.read_document` + `UnifiedArtifactBytes.read_verified`（统一隔离键布局），**不能**用 `ArtifactStore.read_bytes` 落历史 `<run_id>/...` 键（首轮即因此 `ArtifactNotFoundError`，修复后 4/4）。
- 红线取证（1/4/9）：PASS/FAIL 只认容器发布进 MinIO+MySQL 的原生 `results.xml` 计数；父 FAILED 与其 Manifest 全程不被子 Run 改写；protected 资产 checksum 前后一致；父子均带真实 `container_execution_id`；候选补丁文本来自金样、标注 `proposal_source="golden-register (not live LLM)"`，不谎称 live。

### 实际结果（`scratch/mr_four_sample_evidence.json`，`closed=4/4`，计数 tests/failures/skipped）

| 样本 | 父仿真（真实 FAILED） | 子 Run（真实 PASSED） | container_id（父/子，真实） | Manifest 未改 / 资产未改 |
|---|---|---|---|---|
| `bug_full_off_by_one.sv` | 7/4 FAILED | 7/0/0 PASS | `4498c3574846477c8b3640fdbcff7855` / `ed738d30d0474a5caa964fe2ca8df04d` | true / true |
| `bug_fwft_dout.sv` | 7/6 FAILED | 7/0/0 PASS | `a2fa39dc931047e8970841c17512ad49` / `7376ba42f3b047f7bed0822e0ddcd8d6` | true / true |
| `bug_write_when_full.sv` | 7/3 FAILED | 7/0/0 PASS | `a755640fb8fd4e46a4be7b6948aaef9e` / `1bc4289d0d04497f81dff48598884d32` | true / true |
| `bug_reset_keeps_dout.sv` | 7/5 FAILED | 7/0/0 PASS | `b7893fd148fa482989792e6632943dc1` / `a61a69ef3b9243f88c81715ca88a9636` | true / true |

原生 XML 留证于 `scratch/mr4_<run_id>_{pass,fail}.xml`（父 `failures>0`、子 `tests=7 failures=0 skipped=0`，含真实 `hostname`=容器 id、`random_seed`、`/src/examples/fifo/verification/fifo_test.py` 行号）；运行日志 `scratch/mr-four.log`。启动脚本 `scratch/tools/run_mr_four_sample.sh`（`setsid`+绝对日志路径，规避 WSL 会话回收）。

**边界**：本条验收受管容器生命周期 + 真实远程执行身份的端到端闭环，补丁文本为金样（非 live 推理）；live 修复另见 P5-live（其走 `isolation: none`）；真实浏览器审批点击仍 OPEN。四样本均已以受管 Runtime 跑通，与 live 的四样本覆盖互不替代。

### 复现命令

```bash
# WSL，一次性隔离栈（跑完即收口拆容器，实时库不参与）
tr -d '\r' < scratch/tools/run_mr_four_sample.sh | bash
tail -f scratch/mr-four.log      # 看 [mr4] … → CLOSED_MANAGED_PASS 与 驱动退出码 = 0
```

## 2026-12-08 P5b：真实浏览器端到端验收（受管容器 + Monaco Diff + 审批 + 下载重算 checksum）

状态：`BLOCKER-015`「真实浏览器」项**已解除**——本机起真实服务、真实浏览器（非 jsdom/replay）用既有开发者账号 `xtp111` 登录，走通「Run 详情 → Review 补丁 → 浏览器内 `crypto.subtle` 重算校验 → Monaco 并排 Diff → 勾选确认 → Approve → 创建验证子 Run（真实受管容器 PASSED）→ 报告页下载并核验 `results.xml` checksum」全链。父 FAILED 结论与其 `results.xml`、protected 资产全程不被子 Run 改写。整个 P5 其余条款仍在实施中。

### 环境与装配

- 前端：PowerShell `npm run build` 重建 `web/dist`（node 工具链在 Windows 侧，WSL 无独立 node）；产物含 `editor.api-*.js` ~2.7MB chunk，为生产构建，`import.meta.env.MODE !== "test"` 故启用**真实 Monaco**（非桩）。
- 隔离栈：`serve_unified_isolated.py --keep-live --driver scratch/tools/mr_browser_seed.py`（suffix `b5acce550002`）——真 MySQL `cda-uni-mysql-*` + 真 MinIO `cda-uni-minio-*` + v3 API + 统一 Worker + `EDA_ISOLATION=docker` 受管容器（`cda-eda@sha256:c6483fee…`）。`--keep-live` 让栈在种子驱动跑完后常驻供浏览器操作。
- 同源入口：`serve_web.py --dist web/dist`（`CDA_V3_UPSTREAM` 指向隔离栈 API）监听 `8100`，反代 `/api/v3`；Windows 浏览器经 WSL2 `localhost` 转发访问 `http://localhost:8100`（secure context，`crypto.subtle` 可用），`/api/v3/health` 报 `auth=local_token`、`local_login_available=true`。

### 种子（`scratch/mr_browser_seed.py`，复用 MR-4 受管 Harness，停在 PROPOSED）

- 父 Run `f9c36224e548410ca5106e58663847c4` → 受管容器真实 **FAILED**（`tests=7 / failures=4 / skipped=0`），真实 `container_execution_id=b0d879c9e06a460182d315bc6e956b5c`，`results.xml` `sha256:b8a747b0…`。
- 提案 `ce0837352ea6cb01f62127b54dc56a71` → **state=proposed**，design `065b40cf…`、base revision `a2f92367…`、protected digest `sha256:d1b71ff3…`；UI 路径 `/workspaces/local/default/dev/runs/f9c36224…`。
- 种子仅落非敏感标识（`scratch/mr_browser_seed.json`），**不写任何口令**；审批与派生子 Run 由浏览器点击完成。

### 浏览器走查（子代理驱动，逐步截图）

- `xtp111` 登录（明文口令仅本次填入表单，绝不写入文件/记忆/PROGRESS）→ Run 详情 `AgentRepairPanel` →「Review bug_full_off_by_one.sv」。
- 面板显示「Verified base and proposed source checksums」＝**浏览器内** `crypto.subtle` 对 base/proposed 文本重算 SHA-256 与补丁钉住值一致后方渲染；随即挂载 **Monaco 并排 Diff**（`.code-diff`）。
- 勾选「I reviewed the changed RTL and protected input hashes」→「Approve patch」→ 服务端 `POST …/patches/ce08…/approve` → **200 OK**，提案 state 转 approved。
- 「Create verification child run」→ reverify 派生子 Run `937b445fa8044d1b89a073d95617e955`（**新 revision** `0b9ab6590fd541c69d811d6b42405c46`，未覆盖 base）；子 Run 在真实受管容器跑至 **PASSED**。
- 报告页 `/reports/937b445f…`「View results.xml」渲染「Checksum-verified XML testcases」表（浏览器 `verifyDownload` 重算 SHA-256 通过）+「Download results.xml」。
- 截图留证 `artifacts/accept-step1-login.png` … `accept-step7-child-status.png`（9 张，2026-12-08 11:33–11:36）。

### 独立取证（不采信子代理叙述，全部本机/服务端复算）

- 子 Run Manifest v4（直接读真实 v3 API 返回，非子代理转述）：stage `simulation` state `PASSED`、`reason=results_xml_verified`、`counts={tests:7,failures:0,skipped:0}`、`container_execution_id=597c826173f54f8eb8a624e39c6db61b`、result `checksum=sha256:0fa30c6a…`（`results.xml`，4305 B）、`runtime_profile=managed-simulation`、image `sha256:c6483fee…`。存 `scratch/child_manifest_v4.json`。
- 栈日志真实 `docker create`：`--read-only --network=none --cap-drop=ALL --security-opt=no-new-privileges --label cda.managed=1 --label cda.design_revision=0b9ab659… … python -m app.tools.eda.job_simulation`（真实受管执行，非 `isolation:none`）。
- MinIO 直接重算（`scratch/tools/be_minio_hash.py` / `be_minio_counts.py`，凭据运行时读自容器 env、不回显）：从桶 `cda-unified-scratch-b5acce550002` 取回对象并 sha256 —— 子 `4305 B = 0fa30c6a…`（= manifest 钉住）、父 `11373 B = b8a747b0…`（= 种子钉住，**父结论未被改写**）；XML 元素计数 子 `7 testcase / 0 failure / 0 error`、父 `7 / 4 / 0`。已存证 `scratch/browser_child_results.xml`、`scratch/browser_parent_results.xml`。
- fail-closed 观察：一次性 bootstrap 令牌在取 Manifest 后再用即返回「本地令牌已被使用」（401），符合预期；故 checksum 独立重算改走 MinIO 而非二次 API 下载。

**边界**：候选补丁文本来自金样登记（`golden-register`，非 live LLM 推理），与 MR-4 同一诚实口径——本条证明的是**真实浏览器 UI 生命周期 + 真实受管容器闭环**（含浏览器侧 `crypto.subtle` 重算与 Monaco 并排 Diff 实际挂载），不以 jsdom/replay 顶替；本轮为**单样本**（非四样本全跑浏览器）；登录用既有 `xtp111`（遵守用户规则，不建一次性账号）。

---

## 2026-12-08 验收会话：全量回归复跑 + ACCEPTANCE_REPORT + 拆栈

**目标**：独立验收会话生成 `ACCEPTANCE_REPORT.md`（数据只来自真实执行记录），复跑全量门禁确认绿，拆除一次性隔离栈。

### 真实复跑回归（`scratch/acceptance-verify.log`）

WSL 无 `make`，直接调 `make verify` 的实际编排器 `scripts/verify.py --python /home/aw/.venvs/cda/bin/python --record-dir out/records-p55-live`（`EDA_DOCKER_IMAGE=cda-eda:6.9`）：

- **lint**：`uv tool run --offline ruff check app tests` → `All checks passed!`，exit 0（0.3s）。
- **strict**：`pytest tests -q -W error`（`CDA_STRICT_CI=1`）→ **2737 passed, 245 deselected in 1138.80s (18:58)**，exit 0。集成段含真实 Verilator 仿真（`~/.local/eda/bin/make`→`g++`）与真 MySQL/MinIO 用例。
- **fifo**：`run_fifo_sim.py --expected-tests 7` → `tests=7 failures=0 skipped=0 verdict=PASS`，`results_checksum=sha256:21c9c60c…`，`make.run` 21.795s，exit 0。
- **p55-gate**：确定性单测 **67 passed**；红线 4 测试台/Reference Model checksum 未变；replay 基准 12 runs（`fixable_runs=9, fix_rate=0.889, negative_ok=3, hidden_overfit=0`），exit 0。`bug_fwft_dout` replay FAILED 为**预期**（两轮补丁被 `EDIT_RATIO_EXCEEDED` 拒绝，修复率只报告不作门禁）。
- `verify.py` 终态：ruff/严格测试/FIFO/Phase 5.5 门禁均通过，进程正常结束。

### 前端（`scratch/acceptance-{typecheck,build,ui-all2}.log/json`）

- typecheck PASS；build PASS（864 模块、793ms，`editor.api` 2701.98kB / `main` 670.59kB；仅 chunk-size 与 `INEFFECTIVE_DYNAMIC_IMPORT` 非错误警告）。
- vitest 首跑 **754/755（1 failed）**：`ProjectDetailPage.test.tsx:183` `expected '' to be 'Tape-out candidate.'`。单文件隔离重跑 5/5 通过 → 判定为全量并行下受控 `<textarea>` 由 `useEffect` 异步回填、测试同步读 `.value` 的**竞态**（非产品缺陷）。修复：第 183 行同步断言改 `await waitFor(...)`（**增强断言、未放宽、页面实现未改**）。重跑全量 **755 passed / 0 failed（201 suites）**。

### 证据独立复核与工具复探

- `scratch/tools/acc_count_xml.py` 重新统计 MR-4 8 份 + browser 子/父 + live 两样本 child/parent 的 XML 计数，与 JSON 钉住值逐项一致。
- `scratch/tools/acc_tool_probe.sh`（只读）：宿主 PATH 无 EDA 工具；`~/.local/eda/bin` 仅 `verilator/make/coverage`；`cda-eda:6.9` 镜像仅 `verilator`；`sby/yosys/openroad/iverilog/sv2v` 全 MISSING → Phase 9 形式/综合/Netlist、Phase 12 演示后端、商业仿真 **NOT_INSTALLED → BLOCKED**（与 P4 探测一致）。

### 产出与拆栈

- 生成 `ACCEPTANCE_REPORT.md`（243 行，9 节）：结论速览/本轮回归/受管四样本/live 两样本/真实浏览器/BLOCKED 边界/诚实更正/证据索引/结论。
- 拆栈（`scratch/tools/acc_teardown.sh`，`scratch/acceptance-teardown.log`）：SIGTERM 优雅停 `serve_web`(:8100) 与 `serve_unified_isolated`(:8101)，后者 `--keep-live` 清理自行移除 `cda-uni-{minio,mysql}-b5acce550002`；终态无 `cda-uni-*` 容器/进程、端口 8100/8101 释放，**共享 `cda-storage-minio` 仍 Up healthy 未触碰**（`cda-storage-mysql` Exited(127) 为既有状态，非本轮造成）。

**边界**：本轮未改变任何 BLOCKED 项（Phase 9/12/商业仿真 NOT_INSTALLED、BLOCKER-008 OIDC OPEN、P4 23 组需求 pending）；受管/live/浏览器三类外部验收的诚实口径（金样补丁、live 为宿主仿真 isolation none、浏览器单样本）沿用 P5b/MR-4/P5-live 记录，不因本报告通过而扩大。

## 2026-12-08 Feature-First 策略调整：统一管理员配置与 Provider 生命周期

状态：按「激进交付策略调整——解除环境就绪前置依赖」要求，完成下列产品功能实现。不要求所有外部环境就绪，只要求产品功能、接口、安全机制和错误状态处理已实现。

### 已实现

- **双 Canvas → Run 导航**：DesignVerifyPage 预检页接到既有 WorkspaceFlow VerifyPanel，传递准确 task/plan/revision，不自动提交 Run；保护资产漂移时禁止原地 pin。
- **Provider 配置消费**：`bridge_adapter_factory` 已改为消费数据库已审批 spec，不再硬依赖 `CDA_MCP_*` 环境变量；商业品牌（VCS/Xcelium/Questa）各有独立 Adapter 子类；OpenROAD 作为独立开源后端 Adapter（不采用商业许可模型）。
- **OIDC 动态配置**：`OidcSettings.from_store()` 从管理员设置中心读取，数据库优先、环境变量回落；`refresh_access_token()` 实现完整刷新生命周期；`OidcLoginResult` 捕获 refresh_token。
- **OIDC 管理员路由**：`/api/v3/settings/{tenant}/identity/oidc` 配置投影（脱敏）+ `/test` 连接测试（只做 discovery + JWKS 可达性，不执行真实登录，不伪造认证成功）。
- **前端 OIDC 管理页**：`IdentityOidcPage.tsx` 展示当前配置、连接测试按钮、结果展示；SettingsPage 新增 identity 分区内联展示 + 导航入口。
- **LLM Provider 扩展设置**：新增 `llm.timeout_s`（5–600）、`llm.max_concurrency`（1–100）、`llm.max_retries`（0–10）三项租户级设置，补全超时/并发/重试配置能力。
- **依赖锁定**：PyJWT 2.15.1 + cryptography 51.0.1 已通过 `uv pip compile --generate-hashes` 真实解析写入 `requirements.lock`。
- **EndpointGuard 修复**：`allow_private=True` 现在正确覆盖 loopback 地址，允许管理员批准的本地端点通过出站策略。

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `~/.venvs/cda/bin/python -m pytest tests/unit/ -q` | **2696 passed**，98.16s |
| `npm --prefix web run typecheck` | **PASS** |
| `npm --prefix web test -- --run` | **73 files / 764 tests passed**，44.94s |

### 边界

- 未执行真实 OIDC IdP 登录（无真实 IdP 可用）；连接测试只验证 discovery + JWKS 可达性。
- 未执行真实商业 EDA 仿真（无许可证）；Provider 探测只验证配置完整性和端点可达性。
- 未执行真实开源 EDA 工具（yosys/sby/openroad NOT_INSTALLED）；Adapter 和配置接口已实现，工具缺失时返回 NOT_INSTALLED。
- 未拉取 Docker 镜像或安装新工具；本轮只实现产品功能，不要求环境就绪。
- 前端测试使用 mock 数据，不等于真实 API 集成；后端测试覆盖配置消费、验签、刷新、出站策略等核心逻辑。
- 未 Git commit；工作区累积改动保持原状，不擅自提交。

## 2026-12-09 Phase G+H: Unified FPGA/ASIC EDA Implementation Platform

### 概述

将 ChipDesign 从 RTL Verification + Synthesis Platform 演进为 Unified FPGA / ASIC EDA Implementation Platform。

### Phase G: Implementation Platform

#### G1: Capability Registry

- 新建 `app/tools/eda/capability.py`（205 行）：`EDATarget`、`ToolCategory`、`ToolCapability`、`ToolRegistration`、`CapabilityRegistry`
- 新建 `app/tools/eda/tool_registrations.py`（478 行）：13 个工具登记（Yosys、OpenROAD、OpenSTA、nextpnr、Vivado、Quartus、DC、Genus、Fusion Compiler、Innovus、PrimeTime、Tempus、Calibre）
- 四层事实模型：declared → probed → runnable → licensed

#### G2: Flow Definition

- 新建 `app/tools/eda/flow_definition.py`（201 行）：`FlowStage`、`FlowStageEdge`、`ImplementationFlow`（图验证+拓扑排序）
- 新建 `app/tools/eda/builtin_flows.py`（434 行）：6 条内置 Flow
  - FPGA: `fpga-opensource`、`fpga-vivado`、`fpga-quartus`
  - ASIC: `asic-opensource`、`asic-synopsys`、`asic-cadence`

#### G3+G4: FPGA/ASIC 实现模型

- 新建 `app/tools/eda/fpga_impl.py`（143 行）：`FPGATargetConfig`、`FPGAImplementationRequest`、`FPGAResourceUtilization`、`FPGATimingResult`、`FPGAImplementationReport`
- 新建 `app/tools/eda/asic_impl.py`（120 行）：`ASICTargetConfig`、`ASICImplementationRequest`、`ASICPPAMetrics`、`ASICImplementationReport`

#### G5: 商业 EDA 登记

- Capability Registry 已包含 DC、Genus、Fusion Compiler、Innovus、PrimeTime、Tempus、Calibre
- 商业工具通过 `synthesis_commercial.py` 的 `CommercialSynthesisBridgeAdapter` 桥接

#### G6: Artifact/PPA

- 扩展 `ArtifactKind`（+11：NETLIST、TIMING、PLACEMENT、ROUTING、BITSTREAM、GDS、DEF、SPEF、DRC、LVS、PPA）
- 扩展 `StageKind`（+8：STA、FLOORPLAN、PLACEMENT、CTS、ROUTING、BITSTREAM、DRC、LVS）
- 扩展 `EDAStatus`（+LICENSE_UNAVAILABLE）

#### Runner 持久化

- 新建 `app/tools/eda/fpga_runner.py`（275 行）：FPGA 多阶段执行 + ArtifactStore 持久化
- 新建 `app/tools/eda/asic_runner.py`（298 行）：ASIC 多阶段执行 + ArtifactStore 持久化
- 产物通过 `store.put_json()` / `artifact_file()` 写入 MinIO + MySQL

### Phase H: Execution Provider Interface

#### H1-H3: 统一执行接口

- 新建 `app/tools/eda/execution_provider.py`（466 行）
  - `ExecutionProvider` Protocol：`probe_tool` / `submit` / `query` / `cancel` / `collect`
  - `LocalExecutionProvider`：通过 ProcessExecutor 跑白名单命令
  - `RemoteExecutionProvider`：通过 McpBridgeAdapter 走 MCP 桥
  - `resolve_provider()`：根据配置选择本地/远程执行

#### H4: Runner 重构

- `FPGARunner` / `ASICRunner` 改为接收 `ExecutionProvider` 而非 `ProcessExecutor`
- 保留 `from_executor()` 向后兼容
- Runner 不再直接依赖执行传输细节

#### ToolAdapter 层

- 新建 `app/tools/eda/tool_adapter.py`（357 行）
  - `ToolAdapter` Protocol：`prepare_inputs` / `parse_metrics` / `classify_artifacts`
  - `YosysToolAdapter`：FPGA/ASIC 脚本生成、stat 报告解析
  - `OpenROADToolAdapter`：物理设计配置、area/timing/DRC 解析

### 前端

- 新建 `ImplementationCanvasPage.tsx`（221 行）：FPGA/ASIC 实现流可视化
  - Flow 卡片展示（阶段依赖图、工具绑定）
  - FPGA/ASIC 过滤器
  - 阶段状态图例
- 路由：`/workspaces/:tenant/:project/:workspace/designs/:designId/implementation`
- i18n 双语支持

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2851 passed**, 1 skipped |
| `npm --prefix web run typecheck` | **PASS** |
| `npm --prefix web test -- --run` | **73 files / 764 tests passed** |

### 新增测试

- `test_capability_registry.py`：31 项（Registry 操作、内置工具登记、能力评估）
- `test_flow_definition.py`：26 项（Flow 图验证、拓扑排序、内置 Flow 完整性）
- `test_impl_models.py`：26 项（FPGA/ASIC 模型验证、ArtifactKind 扩展）
- `test_impl_runners.py`：19 项（Runner 持久化、Provider 调用链）
- `test_execution_provider.py`：21 项（Protocol、LocalProvider、RemoteProvider）
- `test_tool_adapter.py`：22 项（Yosys/OpenROAD 参数转换和报告解析）

### 边界

- 未执行真实 FPGA/ASIC 实现流（yosys/openroad/nextpnr NOT_INSTALLED）
- 商业工具未真实执行（无许可证）；Adapter 和 Provider 接口已实现
- Implementation Canvas 使用内置 Flow 定义，未从后端 API 动态获取
- signoff 恒为 False，simulation_pass 恒为 False（红线不变）
- 未 Git commit；工作区累积改动保持原状，不擅自提交。

## 2026-12-09 Phase 11 确认 + API 端点 + 前端接线

### Phase 11: 波形感知调试与回归管理（确认已有实现）

审计确认 Phase 11 所有组件已完整实现：

| 组件 | 文件 | 状态 |
|---|---|---|
| 失败窗口采集 | `app/tools/eda/failure_window.py`（100 行） | ✅ 已有 |
| 调试上下文组装 | `app/agent/context/debug_context.py`（86 行） | ✅ 已有 |
| 回归数据库 | `app/persistence/regression_store.py`（349 行） | ✅ 已有 |
| 回归差异模型 | `app/models/regression_diff.py`（129 行） | ✅ 已有 |
| 波形引用 | `app/tools/eda/waveform.py`（29 行） | ✅ 已有 |
| 回归脚本 | `scripts/regress.py` | ✅ 已有 |
| 测试覆盖 | `test_regression_diff_v3.py`、`test_regression_archive.py`、`test_unified_regression.py` | ✅ 已有 |

### API 端点

新建 `app/api/v3/implementation.py`（277 行），提供只读 REST API：

| 端点 | 说明 |
|---|---|
| `GET /api/v3/implementation/tools` | 工具目录（支持 category/target/stage 筛选） |
| `GET /api/v3/implementation/tools/{name}` | 工具详情 |
| `GET /api/v3/implementation/flows` | Flow 列表（支持 domain 筛选） |
| `GET /api/v3/implementation/flows/{id}` | Flow 详情（含阶段顺序） |
| `GET /api/v3/implementation/stages` | 阶段类型枚举 |
| `GET /api/v3/implementation/categories` | 工具类别枚举 |
| `GET /api/v3/implementation/targets` | 实现目标枚举 |

已在 `app/api/v3/app.py` 注册路由。

### 前端接线

更新 `ImplementationCanvasPage.tsx`：
- 启动时调用 `GET /api/v3/implementation/flows` 获取 Flow 定义
- API 不可用时回退到内置数据
- 新增加载状态提示

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2863 passed**, 1 skipped |
| `npm --prefix web test -- --run` | **764 passed** |
| `npm --prefix web run typecheck` | **PASS** |

### 新增测试

- `test_implementation_api.py`：12 项（DTO 转换、目录筛选、Flow 完整性）

### 边界

- API 为只读，不接受写操作
- 前端 API 调用失败时静默回退到内置数据
- 真实工具执行仍受环境阻塞（yosys/openroad NOT_INSTALLED）
- 未 Git commit

## 2026-12-09 Execution Infrastructure（Phase F/G/H 完成）

### 概述

将 Sandbox 从匿名 Docker 容器升级为具有环境描述、资源配置、安全策略、租约管理、生命周期管理和可追溯性的 Execution Environment。

### Phase F: Lease / Heartbeat / Fencing

- 新建 `app/sandbox/leases.py`（444 行）
  - `SandboxLease`：实例级租约（instance_id + worker_id + fencing_token）
  - `SandboxLeaseStore`：租约获取/心跳/释放/撤销/过期扫描
  - `FencingDecision`：fencing token 校验结论
  - 核心场景：旧 Attempt 恢复后不能覆盖新 Attempt 的结果
- 33 项测试（`test_sandbox_leases.py`）

### Phase G: Cleanup Manager

- 新建 `app/sandbox/cleanup.py`（199 行）
  - `CleanupManager`：定时扫描过期租约 + 孤儿实例 + LOST 实例
  - `CleanupReport`：清理周期报告
  - 幂等操作，可后台运行
- 9 项测试（`test_cleanup_manager.py`）

### Phase H: Docker 安全加固

- 修改 `app/sandbox/models.py`：ContainerSpec +memory_swap_mib, +seccomp_profile
- 修改 `app/sandbox/controller.py`：docker create +--memory-swap, +--security-opt=seccomp
- 修改 `app/runtime/whitelist.py`：+memory-swap pattern, +seccomp pattern
- memory-swap 默认等于 memory（禁止 swap 绕过内存限制）

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2976 passed**, 1 skipped |
| `npm --prefix web test -- --run` | **764 passed** |

### 新增文件汇总（本轮 + 前轮）

| 文件 | 职责 |
|---|---|
| `app/sandbox/environment.py` | Environment + ToolchainManifest + ResourceProfile + SecurityProfile |
| `app/sandbox/instance.py` | SandboxInstance 状态机（10 态） |
| `app/sandbox/lifecycle.py` | SandboxLifecycleManager |
| `app/sandbox/leases.py` | SandboxLeaseStore + Fencing 校验 |
| `app/sandbox/cleanup.py` | CleanupManager |
| `app/tools/eda/managed_provider.py` | ManagedExecutionProvider |
| `docs/architecture/execution-infrastructure-audit.md` | 只读审计文档 |
| `docs/architecture/execution-infrastructure-design.md` | 设计与实现文档 |

### 边界

- Environment/Instance/Lease 当前为内存存储，生产需 MySQL 持久化
- gVisor/Firecracker Runtime Adapter 接口已预留，实现待需求驱动
- 磁盘配额/AppArmor/UserNS 依赖部署环境，当前使用 Docker 默认
- 未 Git commit

## 2026-12-09 Execution Infrastructure 最终交付

### Runtime Adapter 接口抽取

- 新建 `app/sandbox/runtime_adapter.py`（408 行）
  - `RuntimeAdapter` Protocol：11 个方法覆盖容器全生命周期
  - `DockerRuntimeAdapter`：包装 HostSandboxController
  - 通用模型：ResolvedImage / RuntimeContainerRef / RuntimeContainerSpec 等
- 20 项测试（`test_runtime_adapter.py`）

### Runner 接入 ManagedProvider

- `FPGARunner.from_managed()` — 支持 Environment/Resource/Security Profile 选择
- `ASICRunner.from_managed()` — 默认 `cda-eda-backend` 环境
- Runner 不再直接依赖 Docker 细节

### API 扩展

新增 4 个端点：
- `GET /api/v3/implementation/environments` — 环境列表
- `GET /api/v3/implementation/environments/{id}` — 环境详情
- `GET /api/v3/implementation/resource-profiles` — 资源档案
- `GET /api/v3/implementation/security-profiles` — 安全档案

### 前端更新

- ImplementationCanvasPage 新增 Environment 展示区
- 从 `/api/v3/implementation/environments` 获取数据
- i18n 双语支持

### 文档交付

| 文档 | 路径 | 内容 |
|---|---|---|
| 审计文档 | `docs/architecture/execution-infrastructure-audit.md` | 5 大模块审计 + 缺失分析 |
| 设计文档 | `docs/architecture/execution-infrastructure-design.md` | 架构总览 + 数据流 + 安全模型 |
| 实现文档 | `docs/architecture/execution-infrastructure-implementation.md` | 模块清单 + 接口契约 + 测试覆盖 |
| 安全文档 | `docs/architecture/execution-infrastructure-security.md` | 威胁模型 + 防护机制 + 审计清单 |

### 最终测试基线

| 层 | 结果 |
|---|---|
| 后端 pytest | **3002 passed**, 1 skipped |
| 前端 vitest | **764 passed** |
| TypeScript | **PASS** |
| 本轮新增测试 | 20 项（RuntimeAdapter） |
| 累计新增测试 | **316 项**（本轮全部） |

### 完整交付文件清单

| 文件 | 行数 | 职责 |
|---|---|---|
| `app/sandbox/environment.py` | 496 | Environment + ToolchainManifest + Profile |
| `app/sandbox/instance.py` | 250 | SandboxInstance 状态机 |
| `app/sandbox/lifecycle.py` | 336 | SandboxLifecycleManager |
| `app/sandbox/leases.py` | 444 | SandboxLeaseStore + Fencing |
| `app/sandbox/cleanup.py` | 199 | CleanupManager |
| `app/sandbox/runtime_adapter.py` | 408 | RuntimeAdapter Protocol + Docker 实现 |
| `app/tools/eda/managed_provider.py` | 248 | ManagedExecutionProvider |
| `app/tools/eda/execution_provider.py` | 467 | ExecutionProvider Protocol + Local/Remote |
| `app/tools/eda/capability.py` | 206 | Capability Registry |
| `app/tools/eda/tool_registrations.py` | 478 | 13 个工具登记 |
| `app/tools/eda/tool_adapter.py` | 357 | ToolAdapter Protocol + Yosys/OpenROAD |
| `app/tools/eda/flow_definition.py` | 201 | Flow Definition 引擎 |
| `app/tools/eda/builtin_flows.py` | 434 | 6 条内置 Flow |
| `app/tools/eda/fpga_impl.py` | 143 | FPGA 模型 |
| `app/tools/eda/asic_impl.py` | 120 | ASIC 模型 |
| `app/tools/eda/fpga_runner.py` | 302 | FPGA Runner（from_executor + from_managed） |
| `app/tools/eda/asic_runner.py` | 333 | ASIC Runner（from_executor + from_managed） |
| `app/api/v3/implementation.py` | 397 | REST API（11 个端点） |
| `app/sandbox/models.py` | +3 | ContainerSpec +memory_swap +seccomp |
| `app/sandbox/controller.py` | +6 | Docker 安全加固 |
| `app/runtime/whitelist.py` | +2 | 白名单 pattern |
| `docs/architecture/execution-infrastructure-audit.md` | 441 | 审计文档 |
| `docs/architecture/execution-infrastructure-design.md` | 266 | 设计文档 |
| `docs/architecture/execution-infrastructure-implementation.md` | 250 | 实现文档 |
| `docs/architecture/execution-infrastructure-security.md` | 273 | 安全文档 |

### 边界

- Environment/Instance/Lease 当前为内存存储，生产需 MySQL 持久化
- gVisor/Firecracker RuntimeAdapter 接口已预留，实现待需求驱动
- 磁盘配额/AppArmor/UserNS 依赖部署环境，当前使用 Docker 默认
- 未 Git commit

## 2026-12-09 Phase 12 端到端 ASIC Flow 闭环（演示级，非签核）

### 目标

解除「yosys/openroad NOT_INSTALLED」阻塞，用真实工具把 FIFO 从 RTL 跑到 GDSII。

### 环境探测（真实输出）

| 项 | 结论 |
|---|---|
| 宿主 `~/.local/eda/bin` | 仅 verilator/make/cocotb/gcc；**无 yosys/openroad/klayout/sby** |
| `cda-eda:6.9` 容器内 | `which yosys/openroad/klayout/sby` 全部 NOT_FOUND；`/opt/eda-tools` 为**空目录**；PATH 不含 `/opt/eda-tools/bin` |
| WSL 宿主 | Ubuntu 24.04.4，无 conda/mamba，apt 无 yosys/openroad |
| `openroad/orfs:latest` | 完整：Yosys 0.68+post、OpenROAD 26Q4-2853-g93e80ffb10、sky130hd/asap7/gf180/nangate45/ihp-sg13g2 PDK |

### 失败的安装尝试（如实记录）

1. `docker/Dockerfile.phase12` 初版（FROM cda-eda:6.9）：apt 装 yosys 成功（Yosys 0.33），但 OpenROAD 两条路径均失败 —— GitHub release 预编译 tarball 404、conda-forge 无 `openroad` 包；`pip install sbv` 报 `No matching distribution found`。**该版本构建出的镜像只有 yosys，不能跑 ASIC flow，已废弃重写。**
2. `docker pull openroad/orfs:v2.0` → `not found`（该 tag 不存在），改用 `latest` 成功。

### 可复现基座

`docker/Dockerfile.phase12` 重写为 `FROM openroad/orfs:latest`，显式导出 `OPENROAD_EXE`/`YOSYS_EXE`/`ORFS_ROOT`，构建期用 `test -x` 硬断言三个工具与 sky130hd PDK 存在（不再用 `|| true` 掩盖缺失）。镜像 `cda-eda:phase12-orfs`（manifest `sha256:e29581905df0…`）构建通过。

### 真实执行结果（sky130hd，FIFO）

流程：`1_synth → 2_floorplan → 3_place → 4_cts → 5_route → 6_final`，全部阶段 PASS。

| 阶段 | 面积 (um²) | 利用率 |
|---|---|---|
| Synthesis | 6,017 | 100% |
| Floorplan | 6,247 | 43% |
| Placement | 6,240 | 43% |
| CTS | 6,795 | 47% |
| Route | 6,795 | 47% |
| Finish | 6,795 | 47% |

耗时：墙钟 23s / CPU 51s。

### 产物（真实 checksum）

| 文件 | 大小 | SHA256（前 16 位） |
|---|---|---|
| `6_final.gds` | 851,448 B | `6e045ffda6c482a9` |
| `6_final.def` | 537,303 B | `b71c951b386ac3d5` |
| `6_final.spef` | 377,678 B | — |
| `6_final.v` | 47,688 B | `aed84b744251be58` |
| `6_final.odb` | 3,064,659 B | — |

### PPA 指标（来自 `logs/sky130hd/fifo/base/6_report.json`，3593 B，sha256=`0b5b26df8bff7c2e`）

| 指标 | ORFS 键 | 值 |
|---|---|---|
| 实例面积（不含 filler） | `finish__design__instance__area` | 6795.27 um² |
| core 面积 | `finish__design__core__area` | 14589 um² |
| die 面积 | `finish__design__die__area` | 16040.2 um² |
| 利用率 | `finish__design__instance__utilization` | 0.46578 |
| 实例总数（含 filler/tap） | `finish__design__instance__count` | 1795 |
| **标准单元数（不含 filler）** | `finish__design__instance__count__stdcell` | **582** |
| 时序单元数 | `...count__class:sequential_cell` | 149 |
| 建立时间 WS | `finish__timing__setup__ws` | +6.10935 ns |
| 建立时间 TNS | `finish__timing__setup__tns` | 0 |
| 保持时间 WS | `finish__timing__hold__ws` | +0.543765 ns |
| 保持时间 TNS | `finish__timing__hold__tns` | 0 |
| fmax | `finish__timing__fmax` | 257.027 MHz |
| 总功耗 | `finish__power__total` | 1.34123 mW |
| 内部/翻转/漏电功耗 | `...power__internal/switching/leakage__total` | 1.04928 / 0.291949 / 2.09563e-06 mW |
| setup/hold DRV 违规数 | `finish__timing__drv__*_violation_count` | 0 / 0 |
| 流程 error / warning | `finish__flow__errors/warnings__count` | 0 / 0 |
| 详细布线 DRC | `reports/.../5_route_drc.rpt`（0 字节） | 0 违规 |

**更正**：本轮早前记录曾写"最终网表含 398 处 `sky130_fd_sc_hd__` 标准单元引用"，该数字来自对 `6_final.v` 的 `grep -c`（**匹配行数**，非实例数），已作废。权威值以 ORFS 报告的 `stdcell_count = 582` 为准。

### 边界（红线 8/9）

- **`signoff: false`**：本轮只证明 RTL→GDS 链路连通与产物完整，**不是签核结论**。
- 未做：DRC（签核级）、LVS、IR drop、EM、多 corner STA、功耗签核。
- 时序为**单 corner**（sky130hd tt_025C_1v80），DRC 口径为**仅详细布线器**，均非签核。
- 未做真实 `app/tools/eda/openroad.py` Runner 端到端（本轮用 ORFS `make` 直接驱动，绕过了 Agent 编排层）。
- 新增 `app/tools/eda/orfs.py`（解析器 + Runner）：`OrfsPPA` / `OrfsReport` / `parse_orfs_report_json` / `parse_route_drc_report` / `require_complete` / `OrfsRunner`。解析器用真实夹具 `tests/fixtures/orfs/` 单测覆盖（28 项），Runner 用假执行器 + 假 ORFS 布局覆盖（34 项）。
- 结果存于 Docker volume `phase12-work`，**实测 56 MB**（results 51M / objects 4.1M / reports 916K / logs 264K / design 24K），未纳入版本库。
- 未 Git commit。

### ORFS Runner 接入 Agent（本轮后续）

**白名单**（`app/runtime/whitelist.py`）：新增 `orfs.flow` = `make`，`flags=("-C",)`，`positionals=4`，`env=("OPENROAD_EXE","YOSYS_EXE")`，自定义 `ORFS_FLOW_PATTERN` 只接受
`/OpenROAD-flow-scripts/...` 路径、`DESIGN_CONFIG=`/`WORK_HOME=` 两个变量、以及 6 个固定阶段目标。
任意 target、安装目录外路径、`..` 穿越、未知 flag、未知 env 全部拒绝（已单测）。

两个非显然的接线约束（实测得出）：
1. **不能用 `cwd` 指向 ORFS 目录**：沙箱 `SandboxPlan.wrap` 会校验 `work_dir` 必须在挂载根内，ORFS 安装目录不在其中会被拒。改用 `make -C <orfs_flow_dir>`，让 `work_dir` 留在 workspace 内。
2. **不能用 `probe_tool` 探测 openroad/yosys**：ORFS 镜像里这两个可执行文件**不在 PATH**（实测 PATH 为 `/opt/orfs-python/bin:...`），PATH 探测会得到假 `NOT_INSTALLED`。改为按安装布局 `tools/install/{OpenROAD,yosys}/bin/` 核对，且**核对必须在执行位置做**（沙箱下 ORFS 只存在于镜像里，见下一节）。
3. **`env` 只在宿主模式生效**：沙箱 `SandboxPlan.wrap` **不透传 `-e`**，`OPENROAD_EXE`/`YOSYS_EXE` 进不了容器。实测容器内**没有**这两个环境变量，但 ORFS `flow/scripts/variables.mk:126/144` 有 `export OPENROAD_EXE ?= $(abspath $(FLOW_HOME)/../tools/install/OpenROAD/bin/openroad)`（`YOSYS_EXE` 同理），默认布局与 `orfs_tool_paths` 完全一致 —— 沙箱模式靠该默认值跑通，不依赖 env 传递。

**Runner**：`OrfsRunner.run()` 走 `RunWorkspace.create("orfs")`（`MANAGED_KINDS` 已登记 `orfs`），RTL 与 `config.mk`/`constraint.sdc` 独占写入 workspace，逐阶段驱动 `synth→floorplan→place→cts→route→finish`（任一阶段失败即停，不继续后续阶段），终态归档 `6_final.{gds,def,spef,v,odb,sdc}` + `6_report.json`，解析 PPA 后过 `require_complete` 门槛。

**修掉一个由真实夹具暴露的 bug**：`5_route_drc.rpt` 为 0 字节是 OpenROAD 的 **0 违规约定**（真实 E2E 已验证），而 `artifact_file` 拒绝空文件 —— 强行归档会把成功流程误判成 `UNSUPPORTED`。改为：解析内容得违规数写入 `OrfsReport.route_drc_violations`，仅在文件非空时归档。

**测试**：Runner 用假执行器 + 假 ORFS 布局覆盖（34 项）；接入真实容器后新增沙箱探测用例 10 项（见下一节）。

### 真实容器内 OrfsRunner 端到端验证（2026-12-09）

上一轮 Runner 只用假执行器验证。本轮在**真实 ORFS 容器**内跑完 `OrfsRunner.run()` 端到端。

**修掉一个真实缺陷（沙箱模式必然假 NOT_INSTALLED）**：原 `run()` 用宿主侧 `path.is_file()` 核对 ORFS 工具，而 ORFS 只存在于容器镜像内、宿主上没有 `/OpenROAD-flow-scripts` —— 沙箱模式下恒为假。改为新增白名单命令 `orfs.tool_probe`（`test -f` / `test -d`，`positional_pattern` 限定安装目录内路径）并由 `_probe_execution_site()` 分流：宿主模式看本地文件系统，沙箱模式进容器判定。探测失败时不驱动任何 ORFS 阶段。

**执行环境**：WSL Ubuntu + Docker Server 29.9.3，镜像 `openroad/orfs:latest`。入口 `scratch/run_verify_orfs.sh` → `python -m scratch.tools.verify_orfs_runner` → 生产装配 `eda_executor(trusted=False)`（不可信输入 fail-closed）。

**实际生效沙箱参数**：`effective=docker`、`image=openroad/orfs:latest`、`CDA_RESOURCE_PROFILE=large`（cpus=4 / memory=8192m / pids=1024）、仓库根 `/mnt/c/.../chipdesign-agent` **只读**挂载 + workspace 单独可写挂载、`--network=none`、`--cap-drop=ALL`、`--security-opt=no-new-privileges`、`--user=1000:1000`、容器内 `timeout --signal=KILL` 看门狗。`CDA_WORK_DIR=/home/aw/cda-orfs-work`（WSL 原生 ext4，避开 drvfs）。

**结果**：`status=OK`、`isolation=docker`、`signoff=false`、`simulation_pass=false`、`route_drc_violations=0`，`run_id=run-20261209T065130Z-27e9fda2647e45788ae44ef633ddf6ec`。六阶段 `synth→floorplan→place→cts→route→finish` 全部驱动成功。

PPA（全部来自工具生成的 `6_report.json`，未补零、未估算）：

| 指标 | 值 |
|---|---|
| instance_area_um2 | 6795.27 |
| core_area_um2 | 14589.0 |
| die_area_um2 | 16040.2 |
| utilization | 0.46578 |
| instance_count | 1795 |
| stdcell_count | **582** |
| sequential_count | 149 |
| setup_ws_ns / tns_ns | +6.10935 / 0.0 |
| hold_ws_ns / tns_ns | +0.543765 / 0.0 |
| fmax_hz | 257027000.0（257.027 MHz） |
| power_total_w | 0.00134123（1.341 mW） |
| setup / hold violation_count | 0 / 0 |
| flow_error_count / warning_count | 0 / 0 |

归档 17 项产物，全部带 checksum：`6_final.{gds,def,spef,v,odb,sdc}`、`6_report.json`、`config.mk`、`constraint.sdc`、`fifo.sv`、六个阶段的 execution 记录与 `request`。

**与手工执行的交叉验证**：本次 `6_report.json` 的 `sha256=0b5b26df8bff7c2ed0498123ce670afecee716274d1b66bf847d3c375a8d111d` 与单测夹具 `tests/fixtures/orfs/orfs_6_report.json` **完全一致** —— 证明夹具确实是真实执行产物，且 Runner 编排与手工 `make` 驱动的指标口径逐字节相同。`6_final.gds` 大小同为 851448 B，但 sha256 与手工那次不同（`379fdac8…` vs `6e045ffd…`）：GDS 头含生成时间戳，属预期非确定性点，非缺陷。

**口径声明不变**：`signoff: false`；时序为单 corner（`single_corner_orfs_finish`），DRC 为仅详细布线器（`detailed_router_only`），均非签核；不替代仿真 PASS。

**测试基线**：后端 **3221 passed**（245 deselected，19m20s，`EDA_DOCKER_IMAGE=cda-eda:6.9`）；ORFS 相关 **72 passed**（解析器 28 + Runner 34 + 沙箱探测与白名单 10）。

### 清理决策更正

本轮曾计划 `docker volume rm phase12-work`，理由写的是"约 3.7GB"。**该体积估算错误**：清理前实测为 56 MB。删除收益可忽略，而该 volume 是 `6_final.gds` / `6_final.def` / `6_final.spef` 的唯一副本（仅 checksum 留在本文档），故**保留不删**。需要回收时再单独批准。

## 2026-12-09 ORFS 接线到产品链路（flow / 存储 / API / 前端）+ 门禁收敛

上一轮只有 `OrfsRunner` 本体与容器内端到端。本轮把它接成可从界面触发、有落库历史、有口径展示的链路，并把 lint 与测试门禁恢复到干净状态。

### 完成项

**Flow 注册**（`app/workflow/unified/builtin_flows.py`）：新增 `ASIC_ORFS_FLOW`（`flow_id="asic-orfs"`、domain=ASIC），6 阶段 `synth→floorplan→place→cts→route→finish` 按端口边相连（网表/LEF/DEF 逐级传递），顺序与 `OrfsRunner` 实际驱动的阶段一一对应。`BUILTIN_FLOWS` 由 6 条变 7 条、ASIC 由 3 条变 4 条。

**存储**（`app/persistence/orfs_run_schema.py` / `orfs_run_store.py`）：`platform_orfs_runs` 用声明式 `TableLayout` 落地（migration `unified_18_orfs_runs`），16 列中只允许 `runner_run_id / report_json / started_at / finished_at` 四列 nullable，且**不给任何列 DEFAULT** —— 一旦漏写字段，MySQL 会静默补零，PPA 就变成假数据；`params_json`（text）/ `report_json`（mediumtext）存 `OrfsReport` 的原样序列化，Runner 没给的就是 `null`，**不在本表重算或补全指标**。主键 `run_id`，两条二级索引按 `(scope_key, status, created_at, run_id)` 与 `(design_id, created_at, run_id)` 收口；不建外键（引用的 design/revision 在另一条迁移链）。store 提供 `submit / claim / finish / get / list_recent / next_pending / abandon_running`，状态机 `pending→running→succeeded|failed` 全部是 CAS（`WHERE status=...`），读写一律按 `scope_key` 收口，失败行保留不覆盖（红线 6）；`SUCCEEDED` 只代表工具正常收尾并产出完整 PPA，**不表示设计被验证通过**。

**后台执行**（`app/tools/eda/orfs_manager.py`）：`OrfsRunManager` 用 `BoundedSemaphore(max_inflight)`（默认 1）约束在飞数量，满了直接 `ConflictError` 而不是无界排队或假装已接受；提交只落 `pending` 后立即返回；对超时未回写终态的 `running` 行按 `abandon_running(reason="worker_lost")` 回收为 `failed`。

**API**（`app/api/v3/implementation.py`）：
- `POST /api/v3/implementation/orfs-runs` → **202**；`extra=forbid`、`rtl_source` ≤256 KiB、`platform` 默认 sky130hd、`core_utilization` 1..95；`require_csrf` + `authz.authorize(CREATE_RUN, target_type="orfs_run")`；`ConflictError` → 409（属"当前不能接受"，不是 500）。
- `GET /api/v3/implementation/orfs-runs`、`GET /api/v3/implementation/orfs-runs/{run_id}`：READ 权限 + 作用域收口，供客户端轮询至终态。
- 未注入 `EnterpriseContext`（没有 MySQL / ArtifactStore）时，写端点统一 **503**「ORFS 后端执行未配置」，绝不返回一个假的 accepted。

**前端**（`web/src/`）：新增 `api/orfs.ts`（契约层）、`api/workspace.ts` 三个方法（`submitOrfs / orfsRuns / orfsRun`）、`components/orfs/OrfsRunPanel.tsx`，接进 Implementation Canvas 页（`WorkspaceFlow` 路由改为下传 `api / ide / canManage`）。取 RTL 走真实链路 `ide.revisions → ide.revision → ide.file`（`IdeSourceFile` 不含正文，必须再取一次 `IdeSourceFileView`）。红线 8 在前端的落点：后端 `report` 是 `dict | None` 且无 response_model 兜底，所以前端逐项运行时校验，**非有限数直接抛错**，缺键显示 `—`，绝不补 0；面板同时呈现 `signoff: false`、`single_corner_orfs_finish`、`detailed_router_only` 三处口径，并明示后端结果不替代仿真 PASS。轮询用派生布尔 `polling` 进依赖数组，避免每次 upsert 重建定时器造成死循环；空正文在客户端拦截、不发 POST（不占在飞名额）；`canManage=false` 时按钮禁用。

**占位骨架核查**（原计划项"删除 ASICRunner/FPGARunner 开源占位分支与 FakeProvider 测试"）：`app/` 下 grep `ASICRunner|FPGARunner|Fake[A-Z]` **0 命中** —— 那批占位实现早已被真实 Runner 取代，本轮**没有代码可删**，只补了文档同步：`docs/architecture/execution-infrastructure-design.md` 的 Runner 层清单改为 `YosysRunner / CocotbRunner / CoverageRunner / SbyRunner / OpenROADRunner / OrfsRunner`，并列出 `orfs.py` / `orfs_manager.py` / `orfs_run_schema.py` 的实际职责。tests 侧唯一保留的 `FakeProviderStore`（`tests/unit`）是记录型替身，属正当用法而非"假成功"骨架，故保留。

### 改动的测试断言（按要求说明理由，非为了让失败变绿）

`asic-orfs` 注册后 flow 计数变化，5 处硬编码断言随之更新：
- `tests/unit/test_flow_definition.py`：`test_six_builtin_flows` → `test_seven_builtin_flows`、`len(BUILTIN_FLOWS)` 6→7、ASIC 阶段 id 集合加入 `asic-orfs`、`list_flows()` 6→7。
- `tests/unit/test_implementation_api.py`：`view.total` 6→7、`len(flows)` 3→4。

两处都在断言旁注明"含 asic-orfs"，避免下一位读者误判为口径漂移。改动前这 5 条确实失败（先复现再修），不是预防性放宽。

### 顺带修掉的真实缺陷（非风格问题）

- `app/persistence/execution_infra_store.py`：`FencingDecision` 只在函数内 import、返回注解写成字符串；因 `from __future__ import annotations` 没在运行期炸，但任何 `typing.get_type_hints()` 会取不到名字。已提到模块级 import。
- `tests/unit/test_oidc_security.py`：`Mapping` **从未 import**（同类 F821）。已补 `from collections.abc import Iterator, Mapping`。
- `.venv` 缺 `PyJWT`（pyproject 已声明 `PyJWT[crypto]==2.15.1`），导致 `test_oidc_security.py` 整模块 skip —— 在 `CDA_STRICT_CI=1` 下本就该判失败。已按锁定版本装齐（实测 2.15.1），本轮全量 0 skip。

### lint 收敛

`ruff check app tests` 从 **196 条降到 0**：`--fix` 自动处理 123 条（F401 / I001 / F541），其余逐条手改 —— app 侧 26 条（E501 换行、SIM105 改 `contextlib.suppress`、F841 删无用赋值、B007 未用循环变量、SIM102/103 合并条件、UP042 / E402 就地修正、B904 补 `from exc`），tests 侧 40 条主要是 **B017 `pytest.raises(Exception)`**，逐例换成真实异常类型（`ConfigurationError` / `StorageBackendError` / `ConflictError` / `AuthenticationError` 等）。**没有加任何 blanket ignore** —— 放宽异常等价于把"抛什么都算通过"写进门禁。

### 验收命令与结果（全部为本次实际执行，日志留 `scratch/strict-run.log` / `scratch/storage-it.log`）

| 门禁 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `uv tool run --offline ruff check app tests` | `All checks passed!` |
| 后端单测 | `.venv/bin/python -m pytest tests/unit -q` | **3167 passed** in 127.51s |
| CI 严格全量 | `CDA_STRICT_CI=1 EDA_DOCKER_IMAGE=cda-eda:6.9 .venv/bin/python -m pytest tests -q -W error -p no:cacheprovider` | **3250 passed, 251 deselected** in 1172.99s（19m32s，**0 skip**） |
| OpenAPI 基线 | 含在上一行：`tests/unit/test_ide_baseline.py::test_legacy_openapi_paths_and_dtos_remain_compatible` | 通过。基线只投影 design + verification 路由（ORFS 是新增子集，不改旧 path/schema 摘要）；同文件的迁移前 11 条 checksum 断言也未变 |
| 真 MySQL / MinIO | `CDA_STRICT_CI=1 CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_storage_docker.py tests/integration/test_run_store_mysql.py tests/integration/test_storage_isolation.py tests/integration/test_orfs_run_store_mysql.py -q` | **12 passed** in 22.30s；其中 orfs 单独定向跑 **6 passed**，含 `test_unified_migration_creates_table_without_defaults`（真 MySQL 8.4 现场建表并核对 information_schema 无列 DEFAULT） |
| 前端 | `npm run typecheck` / `npm test` / `npm run build` | 0 error / **785 passed（75 files）** in 47.32s / built in 777ms |

另把 `tests/integration/test_orfs_run_store_mysql.py` 加进 Makefile 的 `test-mysql` 目标 —— 否则新表只能靠手动指定文件才会被真实容器验证。本机 WSL 未装 `make`，故上表 storage 一行是等价的直接 pytest 命令，未走 make 入口。

### 未完成 / 边界

- ORFS 面板只做提交 + 轮询展示，未接 Canvas 自适应建议、未做多次运行 diff，GDS/DEF 产物不在前端打开。
- 提交后靠客户端轮询，无 SSE / WebSocket；后续应与 v3 Runs 的事件流并到一条通道。
- 红线 9 的口径提示目前是文案级，UI 上没有阻断"拿后端结果替代仿真 PASS"的操作路径，需要与 Runs 页面的证据分栏一起做。
- 未 Git commit。

## 2026-12-09 ORFS 面板浏览器端真实验收（顺带修掉一个阻断缺陷）

上一轮只做到「面板代码已接进 Implementation Canvas」，没有从浏览器真正提交过一次运行。本轮补完：登录 → 打开面板 → 选 revision/RTL → 提交真 ORFS → 轮询到终态 → 与 MySQL 交叉核对。**结论：浏览器端链路已通，但过程中发现前端有一个阻断缺陷，不修就完全无法从界面提交。**

### 验收环境（真实装配，非改写）

统一/ORFS 验收只能跑在一次性隔离实例上（`require_unified_scratch_configuration` 强制平台库为 `cda_unified_scratch_<12hex>`、桶 `cda-unified-scratch-<同12位>`，因此无法叠加在实时 `cda_test` / `cda_main` 上）。实时库与桶**一字节未碰**。

| 项 | 值 |
|---|---|
| v3 后端 | `127.0.0.1:8101`，`scratch/tools/serve_unified_isolated.py --driver scratch.tools.orfs_browser_seed:run --keep-live` |
| 一次性容器 | `cda-uni-{mysql,minio}-4a8056c82e51`（本次验收新建） |
| 平台库 / 桶 | `cda_unified_scratch_4a8056c82e51` / `cda-unified-scratch-4a8056c82e51` |
| 前端边缘 | `127.0.0.1:8100`，`serve_web.py --dist web/dist`，`CDA_V3_UPSTREAM=8101` |
| 沙箱 | `EDA_ISOLATION=docker`、`EDA_DOCKER_IMAGE=openroad/orfs:latest`、`CDA_RESOURCE_PROFILE=large`、`CDA_WORK_DIR=/home/aw/cda-orfs-work` |
| 鉴权 | `CDA_AUTH_MODE=local_token`，用既有本地账号登录，主体 `user:local-admin`（**未新建账号**） |
| 种子设计与 revision | `2eefe24deb224b568954a2ee016f6d31` / `3c9f2312d237422dbc01561b157f0ab1`，RTL 为 golden `fifo`（`top_module=fifo`、`entry_file=rtl/fifo.sv`、DATA_WIDTH=8 / DEPTH=16） |

入口：`/workspaces/local/default/dev/designs/2eefe24deb224b568954a2ee016f6d31/implementation`。

### 阻断缺陷（浏览器第一轮验收才发现）

`web/src/pages/WorkspaceFlow.tsx` 把 `useParams().designId` 直接写在了 `<Route element={...}>` 的 JSX 里。`useParams()` 只能读到**它自己所在路由**的参数，写在 JSX 里等于在父组件（`WorkspaceFlow`）渲染期求值，拿到的是父路由参数 —— `designId` 恒为 `undefined`，面板于是去请求 `designs/undefined/revisions` 被 **422** 挡下，表现为：revision/RTL 下拉全空、`Run ORFS` 永久 disabled、页面上看不到任何错误原因。**单测与 typecheck 都抓不到这个**（路由参数只有真实挂载才生效）。

修复：按仓库既有的同类路由模式新增 `ImplementationRoute` 包装组件，在组件体内取 `useParams()`，并给页面传 `key={designId}` 避免切设计时残留旧状态。

**留证**：`artifacts/orfs-panel-1-before-submit.png`、`-2-after-submit.png`、`-3-terminal.png` 三张文件大小为 101111 / 101113 / 101111 B —— 几乎逐字节相同，正好客观印证当时页面根本没有任何状态推进（不是我看错），故予以保留。

### 一并修的前端问题

- **面板没有 UI 入口**：`DesignShell` 的 `DESIGN_PAGES` 里根本没有 implementation 条目，只能手敲 URL。已加入导航（8 项，`aria-current=page` 正确），并把 `ImplementationCanvasPage` 套进 `DesignShell`（header → shell、筛选按钮 → actions 区）。
- **禁用态看不出来**：按钮只有 `disabled` 属性、视觉仍是可点的主色。改为 `submitEnabled = canManage && !busy && formReady`，可用态才给 `button-primary`，禁用态降透明度 + `not-allowed`。
- **用了不存在的 CSS 令牌**：`--bg-secondary` / `--border-primary` 在 `styles.css` / `tokens.css` 里根本没有，导致选中运行行落到透明背景、文字不可读。换成主题内真实令牌 `--surface-alt` / `--border` / `--text`。
- **i18n 缺键**：新增 `design.implementation`（Implementation / 实现），导航项不再显示裸 key。

### 浏览器真实提交证据

| run_id | 来源 | 状态 / reason | DB 耗时 | requested_by |
|---|---|---|---|---|
| `1ee513bf78884a22ba4550c1c4b14c6b` | API（引导令牌 POST，先证后端） | `succeeded` / `orfs_status_OK` | 09:15:17.12 → 09:15:58.99（约 41.9s） | `user:local-admin` |
| `46f677710326400da6668916dd18320b` | **浏览器面板按钮** | `succeeded` / `orfs_status_OK` | 09:26:47.70 → 09:27:30.01（约 42.3s） | `user:local-admin` |

浏览器路径实测：`POST /api/v3/implementation/orfs-runs` → **202 Accepted**，面板进入轮询，终态后 PPA 表与口径文本渲染成功。浏览器控制台 **0 error**，网络请求 **无 4xx / 5xx**（第一轮那条 422 已随修复消失）。截图：`artifacts/orfs-panel-4-fixed-form.png`、`orfs-panel-5-submitted.png`、`orfs-panel-6-terminal.png`。

### MySQL 交叉核对（`report_json`，全部为工具生成值）

两条运行均：`status=OK`、`isolation=docker`、`signoff=False`、`simulation_pass=False`、`timing_scope=single_corner_orfs_finish`、`drc_scope=detailed_router_only`、归档产物 **17** 项（带 sha256）。

PPA 逐项：`instance_area_um2=6795.27`、`core_area_um2=14589.0`、`die_area_um2=16040.2`、`utilization=0.46578`、`stdcell_count=582`、`instance_count=1795`、`sequential_count=149`、`setup_ws_ns=6.10935 / tns=0.0`、`hold_ws_ns=0.543765 / tns=0.0`、`fmax_hz=257027000.0`、`power_total_w=0.00134123`、violations `0/0`、flow `error/warning 0/0`。面板显示值与 DB 数值逐项一致（未在任何一侧重算或补零）。

**关于"两次结果相同"**：两次 PPA 逐项相等为 `True`。这是同一份 RTL + 同一平台参数的确定性结果，**不是第二次运行的新数据**，也不构成"重复实验可复现"的证据强度；若要说可复现性，需要不同 RTL/参数组合。

### 验收命令（本次实际执行）

| 步骤 | 命令 | 结果 |
|---|---|---|
| 起隔离后端 | `bash scratch/orfs-stack-start.sh` | uvicorn 起来（`setsid nohup`，pid 33714） |
| 等就绪 | `bash scratch/orfs-wait-ready.sh` | `/health` OK 且 `auth=local_token`；ORFS 端点未登录 401 → 证明路由已装配 |
| 起前端边缘 | `bash scratch/orfs-edge-start.sh` | SPA / login / implementation 均 200 |
| 后端先证 | `bash scratch/orfs-api-submit.sh` | HTTP 202，run 入库并跑到终态 |
| 进度轮询 | `bash scratch/orfs-row.sh` | `orfs.tool_probe` 容器内 3 次 exit 0；六阶段 `orfs.flow` 全 exit_code=0 |
| 数据核对 | `bash scratch/orfs-verify-rows.sh` | 见上表 |
| 前端门禁 | `npm run typecheck` / `npm test` / `npm run build` | 0 error / **785 passed（75 files）** / built in 773ms |

`DesignShell.test.tsx` 的导航断言由 7 项改为 8 项（`EXPECTED_LABELS` 增加 Implementation）—— 这是新增导航入口的必然结果，改动前该用例确实失败（先复现再改），不是为了让绿而放宽。

### 安全事项（如实记录，不粉饰）

起栈日志里出现过一次性引导令牌的明文：我的脱敏规则只过滤含「令牌/token」字样的行，裸令牌行漏了出去。澄清事实：该令牌 `one_time` 且已被随后那次 API 提交消费（`HTTP 202`），**现已失效**；作用域仅限 `127.0.0.1` 上的一次性 scratch 实例，不涉及任何持久凭据。已把 `orfs-row.sh` / `orfs-verify-rows.sh` 的过滤改成同时匹配 `cda_lt_[A-Za-z0-9_-]+`。MySQL root 密码始终只存在于容器 env，脚本仅 `docker exec` 时引用 `$MYSQL_ROOT_PASSWORD`，未打印、未落盘。用户账号口令**未写入任何文件或本文档**。

事后用 `scratch/orfs-secret-scan.sh` 扫描本轮落盘产物（只输出命中计数，不输出内容）：`orfs-browser-seed.json` 五类模式全部 0 命中；`orfs-stack.log` 仅 1 行含 `cda_lt_`，无密码、无 `MYSQL_ROOT_PASSWORD=`、无 `CDA_IDE_CURSOR_KEY=`。该行已就地为 `sed` 替换为 `cda_lt_[REDACTED]`（文件行数 394 不变，明文令牌残留 0），原始副本临时放于 WSL `/tmp/orfs-stack.log.bak`，不在仓库内。

另用 `scratch/orfs-check-no-credential.sh` 定向核实账号口令（登录只在浏览器里输入，脚本走的是引导令牌）：`PROGRESS.md` / `README.md` / `AGENTS.md` / `BLOCKERS.md` / `COMPAT.md` / `app` / `docs` / `web/src` / `scripts` / `scratch/tools` 以及 `scratch/` 顶层的 `.sh` / `.json` / `.log` 均 **0 命中**；校验用的临时口令文件放于 WSL `/tmp` 并已删除，不落仓库。

### 清理

删掉纯诊断脚本 `scratch/orfs-probe.sh`、`orfs-diag.sh`、`orfs-fg-try.sh`；删掉前台试跑遗留的一次性容器 `cda-uni-{mysql,minio}-c2adead22c08`。保留可复现脚本（`orfs-stack-start.sh` / `orfs-wait-ready.sh` / `orfs-edge-start.sh` / `orfs-api-submit.sh` / `orfs-row.sh` / `orfs-verify-rows.sh` / `orfs-secret-scan.sh` / `orfs-check-no-credential.sh`）与种子驱动 `scratch/tools/orfs_browser_seed.py`。本次验收用的隔离实例（8101 / 8100 及 `4a8056c82e51` 容器）**当时仍在运行**，供界面复核后再收口。

### 边界 / 未完成

- 仍未 Git commit（含本轮前端文件）。

---

## 前端架构审计与修复（2026-12-10）

完整审计报告：`FRONTEND_ARCHITECTURE_AUDIT.md`。`ACCEPTANCE_REPORT.md` 已追加 §9。

### 审计范围

`web/src/` 全量：API 层（14 文件）/ 页面（10 个）/ 组件 / 画布 / 路由 / i18n / 样式。

### 基线复跑

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm test -- --reporter=dot` | **75 files / 785 tests passed**，exit 0，71s | 本轮终端输出 |
| `npm run build` | **PASS**，built in 740ms | 本轮终端输出 |

### 修复项（本轮解决）

1. **语言选择不持久化**：`I18nContext.tsx` 的 `setLang` 不写 localStorage，`detectLang` 不读。修复：新增 `readStoredLang` + `setLang` 写 `cda.i18n.lang`，写失败如实不静默假装。
2. **中文界面 PPA 表头仍英文**：`orfs.ts` 的 `orfsMetricRows` 标签是英文常量。修复：在 `I18nContext.tsx` 增加 21 条 PPA 行标签翻译 + 5 条分组名翻译；在 `OrfsRunPanel.tsx` 增加 `PPA_LABEL_KEYS` / `PPA_GROUP_KEYS` 映射表，渲染时查翻译。
3. **运行中 isolation 显示 `—`**：`report?.isolation` 在 pending/running 态为空。修复：增加 `ISOLATION_KEYS` 映射，`pending` 显示「等待中」，`docker` 显示「Docker 隔离」，未知值原样展示。
4. **需 reload 才拿到新 bundle**：`serve_web.py` 的 SPA 回退用 `no-cache`（浏览器可复用缓存）。修复：改为 `no-store` 强制每次取新；`/assets` 内容哈希文件加 `immutable` 长缓存。新增 2 项测试保护。
5. **Design Overview 页 404 崩溃**：`Promise.all` 同时加载 design/sourceDraft/structureDraft，legacy 设计的 structure/draft 404 导致整页白屏。修复：拆为三个独立 `useAbortableLoad`，设计元数据失败才整页报错，草稿失败只影响对应区块（显示 CapabilityNotice + 禁用 Commit）。

### 修改文件

- `web/src/i18n/I18nContext.tsx`：+61 行（语言持久化 + PPA/isolation 翻译）
- `web/src/components/orfs/OrfsRunPanel.tsx`：+43 行（翻译映射表 + 渲染替换）
- `scripts/serve_web.py`：+4 行（index no-store + assets immutable）
- `tests/unit/test_serve_web.py`：+27 行（2 项缓存回归测试）
- `web/src/pages/DesignOverviewPage.tsx`：重构为三个独立 `useAbortableLoad`，草稿 404 不崩溃

### 审计结论

前端架构整体健康：API 层完整覆盖 v3 + IDE v1 双契约；结构画布有完整文档模型 / 撤销 / LOD / 草稿降级；验证工作流基于 xyflow + 服务端 catalogue；安全边界清晰（CSRF 内存态 / ETag OCC / 运行时校验 / 不伪造数字）。

---

## Docker 单实例部署（2026-12-10）

### 架构概览

Docker 部署只运行**一套前后端实例**，共享同一存储网络：

```
┌─────────────────────────────────────────────────────────────┐
│  cda-storage_default (Docker network)                       │
│                                                             │
│  ┌─────────────┐   ┌─────────────┐   ┌─────────────────┐  │
│  │ cda-storage │   │ cda-storage │   │     cda-v3      │  │
│  │   -mysql    │   │   -minio    │   │  (backend API)  │  │
│  │   :3306     │   │   :9000     │   │    :8001        │  │
│  └─────────────┘   └─────────────┘   └─────────────────┘  │
│           ▲                 ▲                    ▲          │
│           │                 │                    │          │
│           └─────────────────┼────────────────────┘          │
│                             │                               │
│                      ┌──────┴──────┐                        │
│                      │  cda-web    │                        │
│                      │ (frontend)  │                        │
│                      │   :8080     │                        │
│                      └─────────────┘                        │
└─────────────────────────────────────────────────────────────┘
        │                                           │
        ▼                                           ▼
   localhost:3306                              localhost:8080
   localhost:9000                              localhost:8001
```

### 容器清单（固定单实例）

| 容器名 | 镜像 | 端口 | 职责 |
|---|---|---|---|
| `cda-storage-mysql` | `mysql:8.4` | 3306 | 元数据存储（运行/版本/设计） |
| `cda-storage-minio` | `bitnamilegacy/minio` | 9000/9001 | 对象存储（RTL/日志/产物） |
| `cda-v3` | `cda-app:1.0` | 8001 | 后端 API（v3 企业接口） |
| `cda-web` | `cda-app:1.0` | 8080 | 前端静态页 + 反代 |

### 启动命令（Windows Docker Desktop）

```powershell
# 1. 启动存储（MySQL + MinIO）
docker start cda-storage-mysql cda-storage-minio

# 2. 运行数据库迁移（首次或代码更新后）
docker run --rm --network cda-storage_default `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo" -w /repo `
  --env-file .env `
  -e CDA_MYSQL_PROFILE=main `
  -e CDA_MYSQL_MAIN_HOST=mysql `
  -e CDA_ALLOW_MAIN_DDL=1 `
  cda-app:1.0 `
  /opt/eda/env/bin/python -m app.persistence.migrate schema-apply --allow-production

# 3. 启动后端 API
docker run -d --name cda-v3 --network cda-storage_default `
  -p 127.0.0.1:8001:8001 `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo" -w /repo `
  -e PYTHONPATH=/repo -e PYTHONUNBUFFERED=1 `
  -e CDA_PLATFORM_MODE=enterprise -e CDA_AUTH_MODE=none `
  -e CDA_MYSQL_PROFILE=main -e CDA_MYSQL_MAIN_HOST=mysql `
  -e CDA_MINIO_ENDPOINT=minio:9000 -e CDA_MINIO_SECURE=0 `
  --env-file .env cda-app:1.0 `
  /opt/eda/env/bin/python -m app.api.v3.serve --host 0.0.0.0 --port 8001

# 4. 构建前端（Windows 侧）
cd web; npm run build

# 5. 启动前端服务
docker run -d --name cda-web --network cda-storage_default `
  -p 127.0.0.1:8080:8080 `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo:ro" -w /repo `
  -e CDA_V3_UPSTREAM=http://cda-v3:8001 cda-app:1.0 `
  /opt/eda/env/bin/python scripts/serve_web.py --dist web/dist --host 0.0.0.0 --port 8080
```

### 访问地址

- 前端界面：http://127.0.0.1:8080
- 后端 API：http://127.0.0.1:8001/api/v3/health
- MinIO 控制台：http://127.0.0.1:9001

### 设计约束

1. **单实例原则**：Docker 只运行一套前后端，不支持多租户水平扩展。多实例部署需要额外的负载均衡与会话同步，不在当前范围。
2. **存储共享**：所有容器加入 `cda-storage_default` 网络，通过容器名（`mysql`/`minio`/`cda-v3`）互相访问。
3. **代码挂载**：应用代码通过 bind mount 从宿主挂载，不打入镜像。更新代码后重启容器即可生效。
4. **认证模式**：本地开发用 `CDA_AUTH_MODE=none`（无认证），生产部署需配置 OIDC。
5. **前端构建**：前端在 Windows 侧构建（`npm run build`），产物通过挂载提供给 web 容器。

### 停止与清理

```powershell
docker stop cda-web cda-v3
docker rm cda-web cda-v3
# 存储容器默认保持运行，数据不丢失
```

---

## Workspace 一致性 Phase 1：修复 shared 工作区可见性不一致（2026-12-10）

### 结论

审计确认两个真实缺陷，均已修复并有用例锁定；**不需要任何数据库 Migration**。

| 缺陷 | 表现 | 修复 |
|---|---|---|
| D1 读语义不闭环 | `list_spaces()` 只查成员行与自有工作区，他人 shared 工作区在 `/api/v3/spaces` 里不可发现（读得掉却进不去） | `app/persistence/space_store.py`：新增 shared 发现查询，角色统一记 `viewer`，且不顶低已有条目 |
| D2 写/执行旁路 | `require_workspace_member and visibility is PRIVATE` 让 SHARED 完全跳过所有者校验；写权限依赖调用方记得传 flag | `app/security/authorization.py`：新增 `WORKSPACE_WRITE_ACTIONS` + `_can_modify_workspace()`，写/执行只认「所有者」或「该工作区上角色达标的直接绑定」 |

### 关键实现

- `Principal.role_bound_at()`（`app/security/identity.py`）：只取精确绑定，不接受项目/团队继承——可见性只回答“能不能读”。
- 工作区级绑定角色上限是 `developer`，因此门禁的 required 先钳到该层可达上限，真实角色门槛仍由 `Principal.role_in` 把关；避免把“需要直接成员”误变成“只许所有者”。
- `MANAGE_ASSETS` / `MANAGE_REGISTRY` 一并纳入：二者门槛是 PROJECT_ADMIN，但资源挂在个人工作区里（`app/api/v3/ide_providers.py:211-222`、`app/api/v3/ide_designs.py:687`），原先同样可被 shared 代授。

### 数据库影响

`platform_workspaces` / `platform_memberships` 的列与索引已满足新查询（`visibility` 有值、`owner_subject` 非唯一索引、成员表按 `scope_key` 主键）；改动全部位于查询与判定逻辑，无 schema 变更。

### 测试

新增 `tests/integration/test_workspace_sharing_mysql.py`（2 用户 × 2 工作区，17 用例，覆盖 R1-R5）。

修改前基线（仅新增测试，未改产品代码）：

```powershell
wsl.exe -d Ubuntu bash -lc "cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_workspace_sharing_mysql.py -q"
# 8 failed, 8 passed in 99.05s
# 实证：peer 以项目级 developer + 目标 shared 时 PUT /draft 返回 200（updated_by=user:ws-peer）、POST /tasks 返回 201
```

修复后：

```powershell
# 同文件：17 passed（与 ide_migration_preview、providers_api 同跑 20 passed in 109.49s）
# 回归批次一（draft_assets/ide_design/design_api/design_lifecycle/verification_tasks/simulator_profiles/service_token_quota/workflow_canvas）：1 failed, 89 passed in 328.05s
# 回归批次二（eda_executions/unified_reports/unified_published_dispatch/run_binding/run_input_pin/patch_lineage/debug_execution/verification_plan/design_diff/asset_migrations/providers_api/settings_api）：3 failed, 123 passed in 682.81s
# 回归批次三（api_http/api_fail_closed/run_store_mysql/orfs_run_store/settings_store/llm_providers）：34 passed in 32.26s
# 单元全量：3 failed, 3166 passed in 115.91s
# /home/aw/.local/bin/uvx ruff@0.17.5 check app tests -> All checks passed!
```

上述失败项已全部用 `git stash` 回退到 HEAD 复跑，确认为既有失败，与本次改动无关：

- `tests/unit/test_db_profiles.py::test_unified_schema_methods_reject_test_without_explicit_opt_in`
- `tests/unit/test_legacy_history_api_v3.py::test_v3_app_factory_registers_native_history_without_old_runner`（缺支持原子条件创建的对象存储配置）
- `tests/unit/test_serve_web.py::test_assets_are_served_with_immutable_cache_when_directory_exists`（`web/dist` 静态产物缺失）
- `tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild`
- `tests/integration/test_asset_migrations_mysql.py` 的 3 条 DDL 迁移用例

### 未解决

1. PROJECT_ADMIN 现在无法在他人 shared 工作区里代为取消 run / 改设计：原先靠 `owner_subject` + PROJECT_ADMIN 分支，现统一要求直接绑定。管理员写侧 break-glass 需与 Phase 3 的配额授权范围一起设计。
2. `grant_membership` 允许 PROJECT_ADMIN 直接给自己加工作区级 DEVELOPER 从而获得写权，是否需所有者同意属 Phase 3 设计项。
3. `SpaceAdminStore.get_workspace()` 全仓 0 调用（死代码），留待 Phase 2 清理。

---

## Workspace 一致性 Phase 1.1：安全与验收收尾（2026-12-10）

### 结论

Phase 1「未解决 2」（PROJECT_ADMIN 可自授工作区 DEVELOPER）已闭环；Action 门禁有自动化保障；管理员运维权限只交付设计、**未开放任何新权限**；前端浏览器验收 7 项完成。**未改数据库 Schema、未进入 Phase 2、未创建 Git Commit。**

### P0：成员授权自升迁封堵

审计先穷举全部成员/角色写入入口（`grep -rn 'upsert_membership|remove_membership|replace_idp_bindings' app/`），再逐个判定：

| 入口 | 位置 | 判定 |
|---|---|---|
| `POST /api/v3/memberships` | `app/api/v3/app.py:745-766` | 走 `require_can_grant()`，先读原角色供审计 |
| `DELETE /api/v3/memberships` | `app/api/v3/app.py:768-793` | 同上；IdP 组映射绑定拒绝手删（`:782` 409） |
| 建工作区时补所有者 developer 绑定 | `app/api/v3/app.py:717` | 只写 `owner` 自己，管理员代建也不会拿到控制权 |
| OIDC 组映射整批刷新 | `app/api/v3/app.py:599` → `space_store.py:258-307` | 作用域/角色只来自服务端映射文件（`RoleGrant` frozen + `extra=forbid`），claims 只能命中已配置的组，无自助入口 |
| 首装引导 / 本地授权 | `security/bootstrap.py:81-96`、`security/local_access.py:58-82` | 非 HTTP，且只提升调用者自身主体 |
| 服务令牌签发/撤销 | `app/api/v3/app.py:822-880` | 先过 `CREATE_RUN` 写门禁（Phase 1 的直接绑定要求）再 `_require_workspace_admin` |

`AuthorizationService.require_can_grant()`（`app/security/authorization.py:391-450`）叠加三重限制，顺序上先 `authorize` 再叠加，不给探测留面：

- **不收提权**：授予角色不得高于自身（`:426-430`）。
- **不代作主**：workspace 层非所有者不得替他人增删成员（`:487-493`，`reason=not_workspace_owner`）。
- **不自升迁**：非所有者给自己加任何不低于现状的角色一律拒绝（`:412-425`，`reason=self_privilege_escalation`）；仅两项例外——自助退出（`role=None`）与所有者本人（否则空间锁死）。
- 私有空间对非所有者仍统一 404（`:481-486`），租户管理员也不能代授。

审查提出的四问逐条结论：① PROJECT_ADMIN 无法自授 Workspace DEVELOPER（403 + `denied` 审计行）；② 无批量授权/角色更新等等价提权路径，唯一批量入口是管理员配置的 OIDC 映射；③ Tenant Admin 无法绕过私人空间保护（读需显式 `allow_private_break_glass`，写一律不放）；④ 变更审计含 operator / grantee / from_role / to_role / resource_owner / scope_level 六要素，复用现有 `platform_audit.context_json`。

### P1：Action 门禁完整性与运维权限

- `tests/unit/test_workspace_action_gating.py`（46 条）把「全部 Action 必须被三集合之一显式分类」变成断言：漏分类即失败，新增 Action 无法静默绕过门禁；另覆盖 `min_role`/审计覆盖、只读动作不被成员门禁误拦、写动作逐条走 `_can_modify_workspace()`。
- `docs/ops-authorization-design.md`（202 行，设计稿）：新增 `CANCEL_RUN_OPS`/`RECLAIM_LEASE_OPS`/`RESTORE_EXEC_STATE_OPS` 三个动作与第四集合 `WORKSPACE_OPS_ACTIONS`，独立前缀 `/api/v3/ops/`、独立授予入口（不复用成员接口、不恢复 PROJECT_ADMIN 对他人工作区的普遍写权），异常态判据与故障处理审计契约全部写死；本轮未接线任何路由。

### 前端修正（P0 可达性）

`web/src/components/enterprise/SpaceGovernance.tsx` 把 workspace 层的访问级别（服务端上限 `developer`）当成 `project_admin` 比较，导致「所有者管理自己空间成员」的入口在 UI 上永远不出现、提示语指向无法绑定的层级。改为与服务端同口径：成员管理看所有者 + developer，资源管理看 project_admin **且**直接绑定；新增 `SpaceGovernance.test.tsx`（4 条）锁定该语义，含「服务端拒绝原样呈现、不编造成功」。

### 测试（回归数字口径见下表）

| 命令 | 结果 |
|---|---|
| `CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest tests/unit -q` | **3 failed / 3212 passed**，152.87s |
| `... -m pytest <批次一 8 文件> -q -m storage_docker` | **1 failed / 89 passed**，347.22s |
| `... -m pytest <批次二 12 文件> -q -m storage_docker` | **3 failed / 95 passed / 28 INFRA errors**，673.03s |
| `... -m pytest tests/integration/test_eda_executions_mysql.py -q -m storage_docker`（INFRA 复验） | **28 passed**，71.68s |
| `... -m pytest <批次三 6 文件> -q`（Phase 1 同口径） | **34 passed**，33.69s |
| `... -m pytest tests/integration/test_workspace_sharing_mysql.py tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker` | **26 passed**，129.85s（含新增 25 条真实 MySQL 提权拒绝用例） |
| HEAD 基线（临时回退本轮 5 个文件后复跑失败文件，跑完即还原） | 单元 **3 failed / 43 passed**，23.38s；集成 **4 failed / 34 passed**，126.43s —— 7 条 nodeid 与当前完全一致 |
| `/home/aw/.local/bin/uvx ruff@0.17.5 check app tests` | All checks passed! |
| `npm test`（vitest 全量） | **79 files / 808 tests passed** |
| `npm run typecheck` | 23 个错误全在既有 `*.test.*`，非测试文件 0，本轮新增 0 |
| `npm run build` | built ok |

失败口径：失败文件 5（单元 3 + 集成 2）/ 失败用例 7 / 跨批次重复失败 0 / HEAD 基线失败 7 / 本次新增失败 0。INFRA 单列：`test_eda_executions_mysql.py` 在批次二里 28 条 `INFRA_FAULT: 隔离 MySQL 容器在 60 秒内未就绪`（本机串行建拆容器的既有边界，不放宽就绪窗口），同文件单跑 28 passed，故不计产品失败也不计通过。统计脚本 `scratch/tools/r11_summarize_junit.py`、集合比对 `scratch/tools/r11_diff_sets.sh`、批次定义 `scratch/tools/r11_regression_shards.sh`。

### 数据库影响

无 Schema 变更：审计六要素复用 `platform_audit.context_json`（`owner_subject`/`scope_level` 为既有列），运维设计稿里 `source` 用现值 `'ops'`（VARCHAR(16)）。基线对照刻意避开 `git stash`——Windows git.exe 写操作被沙箱拒绝，而 WSL git 因 `core.autocrlf` 差异把 ~300 个换行符噪声文件判为已修改，整体回退会误伤；改为逐文件 `git show HEAD:<path>` 替换本轮 5 个文件并在 `trap` 里按 md5 核对过的备份还原（`scratch/tools/r11_tree_switch.sh`），事后 `git status`/`git diff --stat` 与切换前一致。

### 未解决（需裁决，本轮未擅自修）

1. `SpaceAdminStore.set_workspace_visibility()` 用 affected-rows 判成败，所有者把可见性写成当前值时 MySQL 返回 0 行 → 抛 404「工作区不存在或不属于当前所有者」（实测 `scratch/tools/probe_visibility_idempotency.py` 两次均 404）。属误导性错误，修法为幂等短路或改判 rowcount 语义。
2. `list_spaces()` 的成员查询不过滤可见性，而 `AuthorizationService._visibility()` 对 private 只认所有者/特批 → 「所有者先授权、后转私有」会让该成员在空间切换器里看到条目但所有读请求 404（实测 `scratch/tools/probe_private_membership_drift.py`：entry `visibility=private, role=developer` + `designs 404`）。推荐在 store 侧过滤非所有者的 private 行（不改 `_visibility` 的私有即所有者规则）；属 Phase 1 读语义变更，等确认。
3. `CDA_AUTH_MODE=none` 下浏览器只有一个隐式身份，viewer 身份的端到端 403 点击无法在 UI 里复现（前端已完全预禁用，Ctrl+S 零请求）；第 5 项验收改用「同源真实 403 + jsdom 组件断言 + 浏览器无误标语义」三重证据交付。
4. Phase 1 遗留 1、3 两项（管理员写侧 break-glass 已转入运维权限设计稿；`get_workspace()` 死代码留待 Phase 2）。


## Workspace 一致性 Phase 1.2：资源发现、授权一致性与 API 幂等性收敛（2026-12-10）

### 结论

Phase 1.1「未解决」第 1、2 两项已闭环：`list_spaces()` 的发现口径与 `AuthorizationService._visibility()` 的读取授权同源，`set_workspace_visibility()` 重复设为同一值返回成功且零写入；顺带修掉前端 `CapabilityNotice` 把 404/503 一律解释成「能力未部署」的语义塌陷。**未改 Schema、未加 Migration、未进入 Phase 2、未创建 Git Commit。**

### 一、变更范围（内容级 14 个文件）

| 文件 | 阶段 | 内容级增量 |
|---|---|---|
| `app/persistence/space_store.py` | B-1 / C | `membership_sql` 增 3 条 WHERE 取舍；`set_workspace_visibility()` 改同事务 `SELECT … FOR UPDATE` + 同值短路 |
| `app/api/v3/app.py` | B-2 | `_spaces()` 不再从 `principal.bindings` 凭空补 WORKSPACE 级条目；导入 `ResourceLevel` |
| `web/src/components/CapabilityNotice.tsx` | D | 48 → 91 行，8 条判定分支 |
| `web/src/components/CapabilityNotice.test.tsx` | D 新建 | 26 条 |
| `web/src/hooks/useEnterpriseSessionIsolation.test.tsx` | E 新建 | 3 条 |
| `web/src/components/enterprise/SpaceGovernance.test.tsx` | E 扩展 | 4 → 6 条（既有条目一字未改，只扩 `mount()`） |
| `tests/integration/test_workspace_discovery_mysql.py` | B 新建 | 17 条真 MySQL |
| `tests/integration/test_workspace_visibility_idempotency_mysql.py` | C 新建 | 12 条真 MySQL |
| `tests/integration/test_space_projection_consistency_mysql.py` | E 新建 | 8 条真 MySQL |
| `SimulatorProfileManager.test.tsx`、`DesignTasksPage.test.tsx`、`DesignWorkflowPage.test.tsx`、`SettingsPages.test.tsx`、`WorkspaceFlow.test.tsx` | D | 6 处错误文案断言按裁决调整，验证目的保留、断言净增 |

明确不动：Schema/Migration、Action Registry、visibility 路由、`require_owner()` 与 `authorize()` 顺序、`bindings_for()`/`role_in()`/`role_bound_at()`、`PlatformDatabase` 全局 rowcount 语义、后端 404 反探测、Sandbox/ResourceLease/WorkerLease、B-3 JOIN、R5 Provider 树、R7 存在性 oracle。

### 二、实测根因

1. **发现与授权不同源**：`membership_sql` 只看 `m.subject`，不看 `w.visibility`；而 `_visibility()` 对 private 只认所有者/特批。于是「先授权、后转私有」的成员在空间切换器里看得到条目，点进去 `GET /designs` 全 404（Stage A 实测 `scratch/tools/probe_private_membership_drift.py`：条目 `visibility=private, role=developer` + designs 404）。
2. **双出口互补回灌**：`session_view` 与 `/api/v3/spaces` 都走 `_spaces()`，但后者还会把 `principal.bindings` 里的 WORKSPACE 级条目无中生有补进列表（`visibility` 只能缺省 null）。只修 store 侧过滤会被这里重新补回——归因实验证实：仅回退 B-2 → 5 failed，仅回退 B-1 → 5 failed，而两种残缺状态下「两端点恒等」断言**本身都通过**，即恒等 ≠ 正确。
3. **changed rows 当命中行用**：pymysql 未启用 `CLIENT.FOUND_ROWS`，同值 UPDATE 恒返回 0，被当成「行不存在」→ 404（实测 `scratch/tools/probe_visibility_idempotency.py` 两次均 404）。
4. **前端错误语义塌陷**：404/503 一律渲染成「capability is not enabled」，把「资源取不到」「接口失败」「后端故障」「工具未装」四种得不出同一结论的事说成同一件。旧组件 × 新断言实测 **16 failed / 10 passed**，通过的 10 条恰为必须保留的 403/409/412/422/Retry/技术细节分支。

### 三、方案与被否决的替代

- **B-1**：`membership_sql` 加 `(m.workspace_id IS NULL OR w.owner_subject = %s OR w.visibility = %s)`。租户/项目级行 `workspace_id IS NULL` 不受影响，`ProjectsPage` 建项目判据原样保留。
- **B-2**：`_spaces()` 中 `current is None and binding.scope.level is ResourceLevel.WORKSPACE → continue`；`role_at_least` 取高合并、Tenant/Project 入账、owner 强制 developer、shared 强制 viewer 且仅在 key 缺失时入账，全部保留。
- **否决 B-3**（`shared_sql` INNER→LEFT JOIN）：按裁决本阶段不实施。
- **C**：`with self._db.transaction()` 内先 `SELECT visibility … AND owner_subject = %s FOR UPDATE`，行不存在 → 404；同值 → 直接 `return`（零写入）；异值 → 原 UPDATE，`owner_subject` 条件保留作纵深防御。否决全局 `CLIENT.FOUND_ROWS`、否决改 `PlatformDatabase` rowcount 语义、否决路由层兜底、否决「0 affected rows 一律视为成功」。
- **D**：判定顺序 `!error → 401 → 403 → 工具码 → 501|显式 code → HTTP_ERROR|HTTP_\d{3} → 404|RESOURCE_NOT_FOUND → status ≥ 500 → 其余仅技术细节`；非 ApiError 走 `error.message`。501/`CAPABILITY_NOT_AVAILABLE` 仅作前端预留，组件 docblock 写明「后端既不产出 501 也不产出该 code，不得反过来用它解释现状」；未新增任何后端错误码。`NOT_INSTALLED`/`UNSUPPORTED`/`LICENSE_UNAVAILABLE` 逐个给出具体原因并断言不得出现「is not enabled」。

### 四、测试

全部真 MySQL（容器 `cda-storage-mysql`，`CDA_STORAGE_IT=1`），无 Mock、无 skip、无断言弱化、无剔除用例。后端新增 37 条（17+12+8），前端新增 29 条 + 扩展 2 条。归因实验：Stage B 同时移除 B-1+B-2 → 5 failed；Stage E 单侧回退各 → 5 failed；Stage D 旧组件 × 新测试 → 16 failed / 10 passed。R2 行为变化（孤儿 membership 不再出现在空间列表）由 `test_orphan_workspace_membership_is_not_listed` 锁定，并在第七节明示。

### 五、回归（五类口径）与 HEAD 基线对照

| 命令 | Phase 1.1 基线 | Phase 1.2 本轮 |
|---|---|---|
| `pytest tests/unit -q` | 3 failed / 3212 passed，152.87s | **3 failed / 3212 passed**，141.18s |
| 批次一（8 文件 `-m storage_docker`） | 1 failed / 89 passed，347.22s | **1 failed / 89 passed**，369.93s |
| 批次二（12 文件） | 3 failed / 95 passed / 28 INFRA，673.03s | **3 failed / 106 passed / 17 INFRA**，456.43s（总数 126 不变） |
| 批次三（6 文件，Phase 1 同口径无过滤） | 34 passed | **34 passed**，27.62s |
| 批次四（含本轮新文件） | 26 passed，129.85s | **63 passed**（26 + 本轮新增 37），336.20s |
| `test_debug_execution_mysql.py` 单跑 INFRA 复验 | （同口径 28 passed） | **17 passed / 0 error**，287.67s |
| HEAD 基线（临时换 HEAD 版本复跑失败用例，跑完即还原） | 单元 3 failed/43 passed；集成 4 failed/34 passed | 单元 **3 failed / 43 passed**；集成 **4 failed**，nodeid 与当前完全一致 |
| `uvx ruff@0.17.5 check app tests` | All checks passed | All checks passed |
| `npm test`（vitest 全量） | 79 files / 808 tests | **81 files / 839 tests**（+31，与新增文件计数闭合） |
| `npm run typecheck` | 23 个错误全在既有 `*.test.*`，新增 0 | **23**，本轮文件 0 命中 |
| `npm run build` | built ok | built in 1.00s |

失败口径：失败文件 **5**（单元 `test_db_profiles.py`/`test_legacy_history_api_v3.py`/`test_serve_web.py` + 集成 `test_draft_assets_mysql.py`/`test_asset_migrations_mysql.py`）/ 失败用例 **7** / 跨批次重复 **0** / HEAD 基线失败 **7** / **本次新增失败 0**。INFRA 单列 **17**：`test_debug_execution_mysql.py` 在批次二里全部为 `INFRA_FAULT: 隔离 MySQL 容器在 60 秒内未就绪`（本机串行建拆容器的既有边界，不放宽就绪窗口），同文件单跑全通过，故不计产品失败也不计通过。7 条真失败均为 `DID NOT RAISE` / 配置断言类，与工作区发现、授权、幂等、错误语义无一相关。

### 六、十项防回归 → 用例映射

| 风险 | 锁定用例 |
|---|---|
| shared 转 private 后直接绑定成员仍从 `session.spaces` 发现该空间 | `test_shared_to_private_revokes_discovery_for_direct_member`、`test_visibility_flip_converges_both_endpoints_together` |
| 只改 `list_spaces()`，却被 `principal.bindings` 补回 | `test_direct_binding_does_not_leak_private_space`、`test_raw_bindings_keep_their_global_semantics` + Stage E 单侧回退归因（各 5 failed） |
| Project/Tenant binding 被误删 | `test_tenant_and_project_bindings_still_appear_in_listing`、`test_project_creation_projection_survives_the_discovery_tightening` |
| Workspace Owner 失去自己的空间 | `test_owner_discovers_and_reads_own_private_workspace`、`test_owner_with_viewer_binding_still_lists_developer` |
| Shared viewer 被提升为 developer | `test_shared_project_member_lists_as_viewer_only`、`test_shared_viewer_binding_is_not_upgraded_to_developer` |
| 同一 scope_key 多来源合并意外降级角色 | `test_shared_developer_binding_is_not_downgraded` |
| Break-glass 获得发现权或写权限 | `test_break_glass_reads_private_space_without_discovering_it`、`test_tenant_admin_cannot_discover_private_space` |
| 非 Owner 改 visibility 从 403 变 404/200 | `test_non_owner_visibility_stays_403` |
| 同值更新返回 200 但有重复状态变更副作用 | `test_same_value_update_leaves_no_other_state_behind`、`test_audit_records_exactly_one_decision_per_call`、`test_concurrent_same_value_updates_all_succeed`、`test_concurrent_opposing_updates_converge` |
| 前端把 `RESOURCE_NOT_FOUND` 再解释成能力缺失 | `CapabilityNotice.test.tsx` › *RESOURCE_NOT_FOUND gets a neutral resource notice*、*a bare 404 without a known code is still not a capability claim* |
| 503 服务故障被解释为未部署 | *a 503 without a tool code is a runtime fault, not a deployment statement*、*nothing infers it from a status code alone* |

另加 `test_listing_role_matches_real_read_capability`：对列出的每一条工作区重放前端投影判据后逐条真实 `GET /designs`，要求「列出来就读得动」。

### 七、只记录不修复

1. **R2 行为变化**：孤儿 Workspace membership（工作区行已删）不再出现在空间列表。这是本阶段接受的变化——这类条目连 `resolve_workspace` 都会 404，摆出来只会误导；已用 `test_orphan_workspace_membership_is_not_listed` 锁定。
2. **R5 实况纠偏**：`useEnterpriseSession` 实测 **7 处调用点**（`ProductShell.tsx:21`、`EnterprisePage.tsx:29`、`IdentityOidcPage.tsx:26`、`LegacyRunPages.tsx:39`、`SettingsPage.tsx:44`、`WorkspaceFlow.tsx:68/92`），不是审计记的 3 处；`App.tsx:84` 的 `path="*"` 布局壳只挂载一次，`useAbortableLoad` 依赖 `[...deps, tick]` 且 `tick` 仅由 `refresh()` 递增，故无轮询、无跨实例失效。本轮不重构 Provider 树，改由 `useEnterpriseSessionIsolation.test.tsx` 3 条把上述结论变成可执行事实。
3. **R7**：`require_owner()` 先于 visibility 判定造成的存在性 oracle 保留，本轮不改已有 403/404 语义。
4. **B-3**：`shared_sql` 的 JOIN 调整未实施。顺带记录其真实语义——`EXISTS` 只看同租户内的 tenant/project 级绑定，故持有租户级绑定者会发现本租户全部 shared 工作区；这与 `_visibility()` 的 SHARED 分支同源，不是缺陷。
5. **`session.roles` 残留披露**：仍输出 `principal.bindings` 全量（含私有工作区绑定行），受「不得修改 `bindings_for()` 全局返回语义」约束保留。逐处核查 10 个 `.roles` 用法后确认 `projectRole()` 只取 tenant/project 层，不构成第二枚举通道，由 `test_roles_field_is_not_a_workspace_enumeration_source` 锁定。

### 八、边界与复现

第五节全部边界逐条遵守；工作树另有 485 个跟踪文件与 HEAD 内容级不同，属此前各 Phase 未提交累积，本轮未触碰、未回退（Stage B/C/D/E 共 4 次临时回退均以 `cp` + md5 复核还原，`scratch/tools/p12_head_baseline.sh` 的 `trap restore EXIT` 输出 `restore verified`）。

统计口径提示：`git diff --ignore-cr-at-eol --name-only` **不遵守**该忽略选项，会给出虚高集合；判据用逐文件 `--numstat`——本轮 3 个 tsc 报错测试文件的字节差恰等于其行数（260/61/58），即整文件仅换行符差异，内容等于 HEAD。

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest \
  tests/integration/test_workspace_discovery_mysql.py \
  tests/integration/test_workspace_visibility_idempotency_mysql.py \
  tests/integration/test_space_projection_consistency_mysql.py \
  -q -m storage_docker
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
cd web && npm test && npm run typecheck && npm run build
```

取证脚本：`scratch/tools/p12_regression_shards.sh`（批次定义）、`p12_head_baseline.sh`（HEAD 交叉验证 + md5 还原）、`p12_classify.py`（INFRA 与真失败分离）、`p12_attribution.sh`（改动归属）、`p12_test_inventory.sh`（用例清单）。

## Failure Evidence Contract Repair — Stage B（方案①：FailureWindow v1 与 CycleTrace v2 分文件双契约）

本轮按批准的方案①把两个记录器的写入路径彻底分开，并把 CycleTrace 接进 Debug 输入链。**未改 FailureWindow v1 契约、未改历史 Artifact、未改 Run 状态机、未统一两契约、未产生任何 VCD 时间定位声明；未执行 Git Commit（HEAD 仍为 `ff774d4`）。**

### 一、变更范围（内容级 13 个跟踪文件 + 6 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/tools/eda/cycle_trace.py` | **新增** CycleTrace v2 契约：`CycleRecord` / `CycleTrace` / `load_cycle_trace()` | 新文件 90 行 |
| `app/verification/packages/drivers.py` | 生产者 A：`CycleBench._record_trace()` 按 schema 2 独立落盘 | +26/-3；写侧补 cwd 门校验（与 `FailureRecorder` 完全对齐） |
| `app/tools/eda/simulation.mk` | 生产者环境：`export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json` | +2/-0 |
| `app/tools/eda/cocotb_runner.py` | 归档侧：独立 `cycle_trace` 引用 + `cycle_trace_error`，与失败现场分名归档 | +29/-0 |
| `app/workflow/v2/schemas.py` | 写侧证据：`cycle_trace` / `failure_window_error` / `cycle_trace_error` + `EvidenceErrorCode` | +11/-0 |
| `app/models/workflow_report_v2.py` | **读侧镜像**同名字段（两侧都是 `extra="forbid"`，只改一侧会"存进去读不回来"） | +9/-0 |
| `app/workflow/v2/simulation.py` | 透传两个判读失败码 | +5/-0 |
| `app/workflow/v2/context.py` | 两条独立读取链、`cycle_failure_cycle`、四态文案、`RENDER_CYCLE_ROWS` | +163/-8 |
| `app/agent/context/debug_context.py` | Phase 11 公开视图新增 `cycle_records`，独立门控 | +15/-1 |
| `app/regression/service.py` | `_evidence_state()` 四态 + `evidence_status` REPORT | +55/-6 |
| `app/workflow/v2/nodes.py` | 事件元数据补 `cycle_trace` | +1/-0 |
| `app/workflow/v2/export.py` | 导出收集补 `cycle_trace` | +1/-1 |
| `docs/config.md` | 环境变量表补 `CDA_CYCLE_TRACE`（注明两记录器分文件落盘） | +1/-1 |
| `tests/unit/test_cocotb_runner.py` | 双证据归档 + 两侧判读失败互不否决 | +72/-0（3 条新用例） |

新增未跟踪文件：`app/tools/eda/cycle_trace.py`、`tests/fixtures/evidence_dual/{evidence_dual_bench,evidence_window_only,evidence_trace_only}.py`（取证测试台，命名刻意避开 `*_test.py`）、`tests/integration/test_failure_evidence_split.py`（12 条真实链路）、`tests/unit/test_failure_evidence_states.py`（17 条）。

明确不动：FailureWindow v1 模型与解析逻辑、v1 `failure_context`（`app/graph/nodes.py` 里的 derived `FailureContext` 属另一概念）、Run 状态机、Design/Revision 权威关系、Sandbox/Lease/Worker 生命周期、其它 EDA Runner、历史 Run 的 Artifact。

### 二、实测根因

1. **写入路径共用一个环境变量**：`FailureRecorder` 与 `CycleBench` 都写 `CDA_FAILURE_CONTEXT`，同一次仿真里谁后写谁覆盖，另一份证据直接消失。
2. **消费者只认 v1**：CycleTrace 的 `inputs`/`observed` 二分在 v1 模型里无处安放，v2 上下文只能把"只有 CycleBench 轨迹"表述成"测试侧没有写出信号采样"——Stage A 已实测钉死该假陈述。
3. **判读失败与未生成不可区分**：runner 读不懂文件时引用变 `None`，下游只能报"未写出"，把已经产出的证据说成不存在。
4. **本轮自检发现的三处真缺陷**（改完才暴露，均已修）：
   - `window_consistent()` 的不变式链会把"只有 FailureWindow、没有 CycleTrace"的正常路径判成契约不一致——等于直接破坏 v1 消费行为；
   - 两套记录器各自的 cycle 计数器被合并进同一个 `failure_cycle`，等于把 FailureWindow 的锚点换成另一个坐标系；
   - 新增的周期表格会顶掉尾部的波形声明（6000 字符预算）。

### 三、方案与被否决的替代

- **采用**：分文件、分契约、双 Artifact。FailureWindow 继续 `CDA_FAILURE_CONTEXT` / `failure_context.json` / `schema_version: 1` / `source: test_recorder`；CycleTrace 走 `CDA_CYCLE_TRACE` / `cycle_trace.json` / `schema_version: 2` / `source: cycle_bench`。
- **否决"统一成一个契约"**：会把 CycleBench 的 inputs/observed 语义塞进 v1，等于改 v1 Schema 并连带历史 Artifact。
- **否决"只修文案"**：Stage A 已实测证明问题不只是措辞，证据在写入阶段就互相覆盖。
- **否决把 cycle 映射成 VCD 时间**：波形时间轴与失败 cycle 的对应关系未经验证，渲染文本显式写"未映射到波形时间"。

### 四、CycleTrace v2 契约定义

`schema_version: 2`（无默认值，缺字段即非法）、`source: "cycle_bench"`、`visibility: visible|hidden`、`cycles: [{cycle, inputs, observed}]`、`failure_cycle`。约束：`cycles` 非空且 ≤32 条；`cycle` 非递减（**允许重复**——`drive()` 预沿检查与 `step()` 后沿检查天然落在同一序号）；末条 `cycle` 必须等于 `failure_cycle`；`inputs` 与 `observed` 严格二分、**不得合并**；单侧信号数 ≤32、标识 `[A-Za-z][A-Za-z0-9_]{0,47}`、值域 ±2^64；文件 ≤128 KiB；`extra="forbid"` + `strict`。非法一律抛契约错误，**不静默降级**。

### 五、测试（14 条要求 → 用例映射）

真实生产者 + 真实消费者，不只测模型序列化：`tests/integration/test_failure_evidence_split.py` 12 条（真实 Verilator + cocotb + `CocotbRunner` + `ArtifactStore` + v2/Phase 11 调试上下文）、`tests/unit/test_failure_evidence_states.py` 17 条、`tests/unit/test_cocotb_runner.py` 新增 3 条。

| 要求 | 锁定用例 |
|---|---|
| 1 CycleBench 独立生成 schema 2 | `test_both_recorders_write_their_own_file_in_one_run` |
| 2 `load_cycle_trace()` 正确解析 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`、`test_illegal_cycle_trace_is_rejected_not_degraded`（6 类非法） |
| 3 FailureWindow v1 仍正常解析 | `test_failure_window_v1_still_parses`、`test_window_only_path_still_valid` |
| 4 两个 Recorder 同跑不互相覆盖 | `test_both_recorders_write_their_own_file_in_one_run`、`test_two_recorders_archive_two_independent_artifacts` |
| 5 inputs/observed 完整保留 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`（断言两侧非空且集合不相交） |
| 6 CycleTrace 独立归档 | `test_recorders_attach_two_independent_artifacts` |
| 7 分别解析失败时状态正确 | `test_cycle_trace_parse_failure_does_not_veto_failure_window`、`test_failure_window_parse_failure_does_not_veto_cycle_trace`、`test_invalid_evidence_is_not_reported_as_absent` |
| 8 Debug Context 能拿到 CycleTrace | `test_public_debug_view_receives_both_records`、`test_*_enhanced_cycle_trace_reaches_debug_context`（v2 强制验收） |
| 9 FailureWindow 缺失不丢 CycleTrace | `test_trace_only_run_does_not_lose_trace_when_window_absent` |
| 10 CycleTrace 缺失不被伪装成窗口缺失 | `test_both_absent_states_are_named_per_contract`、`test_mixed_states_do_not_cross_contaminate` |
| 11 普通 Cocotb 执行不受影响 | `test_plain_cocotb_run_is_unaffected` |
| 12 APB/AXI-Lite/FIFO 增强场景 | `test_fifo_/test_apb_/test_axi_lite_enhanced_cycle_trace_reaches_debug_context` |
| 13 历史 Artifact 无需迁移 | `test_prechange_evidence_payload_needs_no_migration`、`test_real_historical_report_still_loads`（读真实 `artifacts/v2-20261123T031902Z-1961ef7a` 报告）、`test_write_and_read_side_evidence_models_stay_same_generation` |
| 14 不产生 VCD 时间定位声明 | `test_no_waveform_time_claim_anywhere`（凡含"时间"的行必须带否定/限定） |

### 六、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`ff774d4` 导出副本） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3232 passed**，141.47s | 失败子集 **3 failed / 43 passed**（nodeid 与原因完全一致） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，366.85s | 文件不存在（本轮新增） |
| 既有 Verilator 集成 4 文件（`test_fifo_simulation` / `test_workflow_verilator` / `test_llm_debug_regression` / `test_coverage_real`） | **3 failed / 22 passed**，787.16s | 失败子集 **3 failed**（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | — |
| 前端 `npm test` / `typecheck` / `build` | **未跑**：本轮 diff 不含 `web/` 任何文件 | — |

失败口径：失败文件 **5**（单元 `test_db_profiles.py`/`test_legacy_history_api_v3.py`/`test_serve_web.py` + 集成 `test_fifo_simulation.py`/`test_coverage_real.py`）/ 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**。其中集成 3 条单列为环境类：`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`（HEAD 同样 3 条），与本轮改动无关。单元 3 条为 `DID NOT RAISE` / 配置断言类，调用链落在 `platform_db.py`、`unified_artifacts.py`、`serve_web.py`，与本轮 13 个文件无交集。

### 七、只记录不修复

1. v2 调试上下文只消费 `evidences[0]`；`additional_suites` 里的 CycleTrace 不进调试输入（本轮不扩大范围）。
2. `evidence_status` 只对新回归批次产出；历史 `runs/regression.db` 记录没有该 Artifact（按要求不做迁移）。
3. 两套 cycle 计数器仍然不同源（设计如此），报告与渲染都显式标注"测试侧序号、未映射到波形时间"。
4. 取证脚本与 HEAD 导出副本留在 `scratch/`（`scratch/head-baseline/` + `scratch/tools/head_baseline.tar`，各约 17 MB），其中 `.env` 副本已删除。

### 八、边界与复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py tests/unit/test_cocotb_runner.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
# HEAD 基线（只读导出，不动工作树）
git archive --format=tar --output=scratch/tools/head_baseline.tar HEAD
wsl -d Ubuntu --cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/head-baseline \
  /home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_db_profiles.py \
  tests/unit/test_legacy_history_api_v3.py tests/unit/test_serve_web.py -q
```

取证脚本：`scratch/tools/fw_exp_chain.py`（真实 v2 链路，可选输出文件）、`scratch/tools/fw_probe_dual.py`（双记录器同跑）、`scratch/tools/fw_probe_versions.py`（多版本 Artifact 重复取回稳定性）。

## Stage C-WP-A：Multi-Suite Evidence Aggregation（TD-01）

把 Debug 输入从"单 suite 证据"扩展为"多 suite 独立证据"：一次 Debug 调用能看到**所有**失败 suite 的独立失败摘要与可用证据，同时遵守 Token Budget、保留每份证据的来源与语义。**未执行 Git Commit（HEAD 仍为 `e6e297e`）；未处理 TD-02 / TD-04；未改 FailureWindow v1 与 CycleTrace v2 契约、生产者、loader、原始 Artifact。**

### 一、变更范围（内容级 4 个跟踪文件 + 1 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/workflow/v2/context.py` | per-suite 证据模型、多 suite 构造、确定性分层预算渲染 | +597/-101（含 `SuiteEvidence` / `SuiteAllocation` / `failing_suites` / `allocate_suites` / `_suite_*` / `_plan_render`） |
| `app/workflow/v2/nodes.py` | Debug Gate 改为收集全部失败 suite；首个仍作归因锚点 | +15/-6 |
| `tests/integration/test_failure_evidence_split.py` | 真实链路补多 suite 断言 | +11 |
| `docs/tech-debt.md` | 追加 TD-01 实施记录与 ENV-01 版本描述更正（不删改原结论） | +35 |
| `tests/unit/test_debug_context_multi_suite.py` | **新增** 16 条（15 场景 + 真实调用链） | 新文件 531 行 |

`app/workflow/v2/schemas.py` 与 `app/models/workflow_report_v2.py` **未改**：`SimulationEvidenceV2` 已具备 `suite` / `additional_suites` / 两份证据引用与两个错误码，本轮不需要新增字段，因此不存在双侧镜像风险。

### 二、选择规则与数据模型

- `failing_suites(evidence)`：按**原始顺序**（主 suite 在前、附加 suite 按注册顺序）收集全部 `failures > 0 and not timed_out` 的 suite；缺证据的 suite 不会被跳过，通过的 suite 不进详细证据（只计入 `overall_counts`）。
- `SuiteEvidence` 每段独立承载：suite 身份、原始顺序 `position`、计数、`timed_out` / `exit_code`、失败用例明细、FailureWindow（引用 / 采样 / `failure_cycle`）、CycleTrace（引用 / 记录 / `cycle_failure_cycle`）、原始数量与 `truncated`、备注。
- 不变式：两份证据各自校验（只引用不解读、只解读不引用都算契约不一致）；**两套 cycle 计数器在每个 suite 内仍是两个字段，不合并、不推导**。
- 顶层字段继续镜像**首个**失败 suite，保持与 Stage B 单 suite 行为兼容；新增字段全部带默认值，旧 `DebugContext` Artifact 仍可解析并照常渲染。

### 三、Token Budget（`DEFAULT_CONTEXT_CHARS = 6000` 未扩大）

1. 第一层（强制层）：头部 + 每个失败 suite 的身份 / 失败摘要 / 两份证据的独立状态 —— 任何预算下都保留；
2. 第二层：剩余预算**平均**分给各 suite 的详细证据（前若干个 suite 各多 1 字符，确定性）；
3. 第三层：每个 suite 的周期记录最多渲染 `RENDER_CYCLE_ROWS = 16` 条；
4. 第四层：发生截断时显式声明 **原始 / 提供 / 省略** 数量与完整 Artifact 引用。

强制层本身超过预算时**不裁掉任何 suite**（去掉失败用例明细与备注，保留身份 + 摘要 + 证据状态 + 波形免责行），此时返回值可能略长于预算——宁可超预算也不静默删证据。

### 四、测试（15 场景 + 真实调用链，全部通过）

`tests/unit/test_debug_context_multi_suite.py` 16 条：单 suite 兼容 / 两 suite / 三 suite / 主 trace+附加 window / 主 window+附加 trace / 主失败附加通过 / 主通过附加失败 / 窗口判读失败不影响他人 trace / trace 判读失败不影响他人 window / 无证据 suite 仍保留摘要 / 计数器不串用 / 预算不足仍保留全部摘要 / 32 条截断声明 / 渲染与分配确定性 / 旧上下文仍可解析渲染 / **真实调用链**（`make_debug_gate_node` → `build_debug_context` → `render_debug_context` → `make_debug_patch_node` → `services.debugger.repair()`，断言 `failure_report` 含全部失败 suite）。

### 五、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`e6e297e`） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3248 passed**，135.26s | 同样 3 条失败（nodeid 与原因逐字一致） |
| `pytest tests/unit/test_debug_context_multi_suite.py -q` | **16 passed**，6.87s | 文件不存在（本轮新增） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，373.95s | 12 passed（Stage B 基线） |
| 既有 Verilator 集成 4 文件 | **3 failed / 22 passed**，795.35s | 同样 3 条（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | All checks passed |

失败口径：失败文件 **5** / 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**；集成 3 条单列为环境类（`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`）。

### 六、只记录不修复

1. 通过的 suite 不进入详细证据（按任务书要求），只计入 `overall_counts`。
2. `evidence_status`（TD-02）仍未接入调试上下文。
3. 强制层超预算时允许返回值略长于 `total_chars`；若将来要求严格上限，需先裁决"删证据"与"超预算"哪个可接受。
4. 前端未改（`web/` 无改动），未跑前端三命令。

### 七、复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_debug_context_multi_suite.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
```

## Stage C-WP-A 补充修补（授权五项 + 用例缺失型失败）

按授权在 WP-A 基础上追加六项修补，只改 `app/workflow/v2/context.py` 与测试；**未执行 Git Commit（HEAD 仍为 `e6e297e`）**。

1. **锚点保护**：只有锚点 suite（原始顺序中第一个 `failures > 0 and not timed_out`）保持 fail-closed；其他失败 suite 的证据契约违规降级为新增 `rejected` 状态 + 备注，不再阻断整轮 Debug。
2. **失败用例截断声明**：`failed_tests_total` 记录 Artifact 总数，超过 64 条时渲染声明 原始 / 提供 / 省略 与 `results.xml` 引用。
3. **被排除 suite 可观测**：新增 `DebugContextV2.excluded`（`ExcludedSuite`），覆盖 `passed` / `timed_out` / `missing_testcases` / `skipped` / `exit_code`；进第一层但不作锚点、不进详细证据。
4. **类型化证据状态**：`window_state` / `trace_state`（`absent` / `invalid` / `archived` / `provided` / `rejected`）与引用 / 失败码 / 记录一致性校验；旧 Artifact 无该字段时为 `None`，渲染按引用与记录推导。
5. **position 语义与身份约定**：`position` 明确为“本上下文内原始顺序”，`suites` 与 `excluded` 各自严格递增且互不重叠；稳定身份是 `suite`，身份缺失只允许单 suite（legacy）且 `position=0`。
6. **用例缺失型失败**：`tests ≠ expected_tests` 且 `failures == 0` 的 suite 进 `excluded`（`reason=missing_testcases`），可见但永不作锚点；全部 suite 都无失败用例时仍然 fail-closed。

测试：`tests/unit/test_debug_context_multi_suite.py` 16 → **23 条**（新增 7 条：非锚点降级 / 锚点仍 fail-closed / 失败用例截断声明 / 五类排除原因 / 用例缺失可见且不作锚点 / 类型化状态与旧 Artifact / position 与身份不变式）。

回归：`uvx ruff@0.17.5 check app tests` All checks passed；`pytest tests/unit -q` **3 failed / 3255 passed**（同样 3 条既有失败，新增 7 条与计数闭合）；`pytest tests/integration/test_failure_evidence_split.py -q` **12 passed**，358.27s。**本次新增失败 0。**

## Stage C-WP-C：证据根并发隔离独立验证（TD-04）

零产品代码、零 API/Schema 触碰；**未执行 Git Commit（HEAD 仍为 `e6e297e`）**。

- **公共约定**：`tests/conftest.py` 新增 `repo_evidence_root` 夹具，约定仓库内测试产物根为
  `scratch/pytest-evidence/<name>-<pid>`。命名不能以 `pytest_` 开头——pytest 会把 conftest 里该前缀的属性
  当钩子注册，实测直接 `AssertionError: ... is not a hookable attribute`。
- **验证用例**：新增 `tests/integration/test_failure_evidence_concurrency.py`（3 条）——约定本身是 pid 域的；
  **真实并发**（两个子进程同时跑同一批取证用例，覆盖 `module-<pid>` 与 `chain-fifo-<pid>`，运行期轮询证据根、
  断言两边各自的根都出现过、两边 `2 passed`、输出无 `ArtifactNotFoundError`）；顺序复跑两次稳定。
- **实测**：`test_failure_evidence_concurrency.py` **3 passed / 134.20s**；`pytest tests/unit -q`
  **3 failed / 3255 passed**（同样 3 条既有失败）；`uvx ruff@0.17.5 check app tests` All checks passed。
  **本次新增失败 0。**
- **范围**：未改任何 `app/` 代码、未改 `pyproject.toml`、未改既有测试断言语义、未清理 scratch、未删基线材料。

### 只记录不修复

1. 并发用例使该文件运行时间增加（本轮 134.20s）；是否用环境变量门控需另行裁决。
2. 未验证 pid 复用场景（前一轮崩掉留下的旧根会被同 pid 的新进程清掉，属预期清理）。
3. TD-02 仍未处理。

## Stage C-WP-B：历史 `evidence_status` 只读补算（TD-02）

**只读补算，不写回历史库、不建 Migration、不碰 API；未执行 Git Commit（HEAD 仍为 `e6e297e`）。**

- **新增模块** `app/regression/evidence_history.py`：`mode=ro` + `PRAGMA query_only=ON` 打开回归库，按已归档
  Artifact 重新判读两份证据的状态。状态比运行期四态多一个 `unknown`（Artifact 现在取不回 / 引用非法 /
  未提供存储）；`provided` 只在能从该行调试上下文**正面确认**被消费时才给，上下文读不出来时只给
  `archived` + 备注，**绝不伪造**。
- **CLI**：`scripts/regress.py --evidence-status [--db PATH]` 与 `scripts/run_ladder.py --evidence-status
  [--db PATH]`，只读输出 JSON（`summary` + 逐行 `runs`），不启动任何工具；与运行/汇总参数混用直接报错。
- **实测（真实历史库 `runs/regression.db`）**：140 条 run、`recorded_evidence_status=0`；
  `failure_window` absent 84 / unknown 56（Artifact 已被清理）；`cycle_trace` absent 140（Stage B 之前无此契约）；
  补算前后数据库 sha256 一致（`db_unchanged True`）。
- **测试**：新增 `tests/unit/test_regression_evidence_history.py` 12 条（absent / unknown / invalid / archived /
  provided / 上下文不可读不猜 / 补算不改库 / 不支持的 schema 拒绝 / 库不存在拒绝 / 汇总计数 / 引用非法）。
- **回归**：`uvx ruff@0.17.5 check app tests` All checks passed；`pytest tests/unit -q`
  **3 failed / 3267 passed**（同样 3 条既有失败）。**本次新增失败 0。**

### WP-A 最终验收（同轮完成）

多 Suite 证据链完整回归一次跑通：`tests/unit/test_debug_context_multi_suite.py`（23）+
`tests/unit/test_failure_evidence_states.py`（17）+ `tests/integration/test_failure_evidence_split.py`（12）+
`tests/integration/test_failure_evidence_concurrency.py`（3）= **55 passed / 522.24s**，
覆盖真实 Verilator 链路、Debug Gate → 上下文 → 渲染 → `debugger.repair()` 全链与并发隔离，
**未发现遗留阻塞问题**。

### 只记录不修复

1. `provided` 只能确认“调试上下文里出现了该证据”，无法还原当时渲染给模型的完整文本。
2. 补算结果目前只有 CLI 消费；未落 Artifact、未进任何报告或 API。
3. ENV-01 仍未处理；工作树全部变更未提交，等待人工验收。

## Stage C 收口补测（WP-A/B/C 之后的验证缺口）

WP-A 改了 `app/workflow/v2/context.py` 与 `nodes.py`，但 v2 工作流级集成批次当时未重跑；本轮补齐，并对当前 HEAD 重新做基线对照。**未执行 Git Commit（HEAD 仍为 `e6e297e`）。**

| 命令 | 本轮 | HEAD 基线（`e6e297e` 只读导出副本） |
|---|---|---|
| 既有 Verilator 集成 4 文件（`test_fifo_simulation` / `test_workflow_verilator` / `test_llm_debug_regression` / `test_coverage_real`） | **3 failed / 22 passed**，765.85s | 失败子集 **3 failed**（同一 nodeid、同一 reason） |
| `tests/unit` 全量 | **3 failed / 3267 passed**，124.29s | 失败子集 **3 failed / 43 passed**（nodeid 与原因逐字一致） |
| 证据链四文件（多 suite 23 + 四态 17 + 真实链路 12 + 并发 3） | **55 passed**，522.24s | — |
| `uvx ruff@0.17.5 check app tests` | All checks passed | — |

结论：多 suite 聚合与六项修补**没有**在 v2 工作流级集成测试中引入任何回归；五类口径——失败文件 5 / 失败用例 6 / 跨批次重复 0 / HEAD 基线失败 6 / **本次新增失败 0**；集成 3 条单列为环境类（`EDA_DOCKER_IMAGE 未配置`）。

基线副本 `scratch/head-baseline-e6e297e/` 与 `scratch/tools/head_e6e297e.tar`（各约 17 MB）保留为证据；其中 `.env` 副本已删除。
