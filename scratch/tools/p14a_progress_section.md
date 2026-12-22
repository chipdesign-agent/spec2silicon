## Phase 14-a 收尾：中间生成物清理（2026-12-14）

按"完成后清理不需要的中间生成物"的要求执行，**先取证归属再删**，且遵守
`docs/scratch-retention.md` 既有约束（运行目录只走受管白名单 + 逐项 `--run-id`，
不通配符、不全量隐式删除、不碰 `scratch/tools/`）。

### 1. 容器回收（走 `scripts/reclaim_containers.py`，先预览后 --apply）

DRY-RUN 输出：`owned: 2  foreign(ignored): 4  will remove: 2`，候选是两条已退出的一次性隔离栈
`cda-uni-minio-1d68637d0302` / `cda-uni-mysql-1d68637d0302`。`--apply` 后 `removed: 2`。

保留未动：`cda-v3`、`cda-web`（compose 固定容器，`is_compose_service` 判为 foreign）、
`cda-storage-mysql`（`Exited (127)`，属既有 OCI bind-mount 问题，需要时 `docker start` 恢复）、
`cda-storage-minio`（`Up 2 hours (healthy)`）。归属前缀盲区（`cda-uni-` / `cda-diag-`）
是 Phase 11 修的，本轮实测生效——否则这两条孤儿容器工具永远看不见。

### 2. 浏览器 profile 与编译缓存（`scratch/tools/p14a_clean.py`）

删除前核对：`Get-Process chrome` 计数 **0**（msedge 31 个是用户自己的浏览器，与这些目录无关）；
19 个 `scratch/chrome-*` 目录内容全是 Chrome profile
（`ActorSafetyLists` / `Crashpad` / `Default` / `*_crx_cache/metadata.json`），**不含任何截图或运行证据**，
需要的截图早已归档到 `artifacts/`。这些目录与台账引用无交集。

| 目标 | 体积 | 文件数 |
|---|---|---|
| `scratch/chrome-*` × 19 | 862.47 MiB | 8,071 |
| `scratch/p13_vpi/sim_build`（Verilator 编译缓存，同级 `results.xml` 保留） | 1.13 MiB | 30 |
| **合计** | **863.60 MiB** | **8,101** |

`.gitignore:37 /scratch/*` 与 `:27 /out/` 证明这些都不是被跟踪文件（`git check-ignore -v` 实测命中），
删除不影响仓库内容；`scratch/p13_vpi/results.xml` 删除后复查 `exists=True`。
宿主侧效果：`df -h /mnt/c` 由 `365G used / 36G avail / 92%` 变为 `364G used / 37G avail / 91%`。

### 3. 运行目录：只删过保留期且未被指名的

第一版 `scratch/tools/p14a_runs_clean.py` 把候选枚举交给
`app.runtime.workspace.cleanup_candidates(older_days=7)`，它会为 `scratch` 下**每一个**子目录
读 meta / 结束标记 / `KEEP` / 符号链接；在 `/mnt/c`（drvfs 9p）上对 7,637 个目录做这套复核
实测超过 33 分钟仍未产出清单（与 `PROGRESS.md` 中 2026-12-06 那次 22 分钟记录同源），
加上我把它接在 `| tail -12` 后面吞掉了全部进度，属于可观测性失误，已终止该作业。

重写为 `scratch/tools/p14a_runs_batch.py`：候选只用目录 mtime 粗筛（一次 `iterdir` + `stat`，
无递归），**判定与删除仍走受管入口** `clean_scratch(run_ids=[name], older_days=7, dry_run=False)`
——它逐项复核"受管 kind + 已结束 + 无 `KEEP` + 非符号链接 + 过保留期"，不合格抛
`ConfigurationError`，脚本逐个捕获记为 skip，因此不存在绕过保留策略；日志带 `flush=True`，
每 25 个一行进度。实测枚举 50s、删除 135s（`--workers 8`）。

保留基线不变：候选一律由受管白名单给出，剔掉被 `PROGRESS.md` / `COMPAT.md` /
`ACCEPTANCE_REPORT.md` / `BLOCKERS.md` / `docs/**` / `runs/*.db|*.sql` 正文指名的目录
（正文共出现 242 个 `run-*` 名字，其中 82 个曾实际存在，全部保留）。

先跑 30 个计时：`TOTAL: removed=29 skipped=1 耗时 32.2s`（日志
`scratch/tools/p14a_batch_probe.log`），确认可接受后再跑全量。

| 步骤 | 结果 | 证据 |
|---|---|---|
| `scratch/run-*` 总数 | 7,637 | `p14a_batch_dry.log` |
| 台账指名保留 | 82 | 同上 |
| 过 7 天且未被指名（mtime 粗筛） | 3,182 | 同上 |
| 计时样本 `--limit 30 --apply` | removed 29 / skipped 1，32.2s | `p14a_batch_probe.log` |
| 正式一轮 `--workers 8 --apply` | 候选 3,153 → **removed 3,135 / skipped 18**，135.2s | `p14a_batch_apply.log` |
| 剩余 `run-*` | 4,473（7 天保留期内，或受管复核不合格 → 按策略不删） | `p14a_check_cited.py` |

18 个 skip 全是同一类：`ConfigurationError: [CONFIGURATION_ERROR] 工作区状态变化或非白名单，
停止清理`——即缺受管标记/结束标记的目录，按 `docs/scratch-retention.md` 本就不允许删，
保留原样。另删 `examples/fifo/sim_build`（1.3 MiB，Verilator 编译缓存，
`git check-ignore -v` 命中 `.gitignore:25:sim_build/`，`git ls-files` 0 条，`make` 可再生）。

清理后复查（`scratch/tools/p14a_verify.sh` + `p14a_check_cited.py`）：
`RESULT: ALL-CITED-PRESENT`，台账指名 82 个目录全部仍在；
`scratch/p13_vpi/results.xml`、`scratch/tools/p13d/{ruff_official,ruff,unit,fifo_verify,p55_gate}.log`
逐个抽查存在，`chrome-*` 归零，`sim_build` 归零。

**本阶段合计回收**：`scratch` 由 3,868.42 MiB / 159,267 files 降至 **1,969.87 MiB / 105,264 files**
（−1,898.55 MiB / −54,003 files，其中浏览器 profile 与编译缓存 863.60 MiB / 8,101 files、
运行目录约 1,034 MiB / 45,902 files），另 `examples/fifo/sim_build` 1.3 MiB；
容器 `removed: 2`。宿主 `df -h /mnt/c` 由 `365G used / 36G avail` 变为 `363G used / 38G avail`。

### 4. 明确不删

- `scratch/tools/`（`.gitignore` 用 `!/scratch/tools/` 反向保留，是正式维护工具与记账引用目标）；
  本轮新增的取证脚本都放在这里，因为 PROGRESS/COMPAT 正文要指向它们。
- `out/`（91.51 MiB）与 `artifacts/`（62.21 MiB）：Phase 9–13 的真实报告与截图。
- `web/dist/`（3.87 MiB）：`npm run build` 门禁的产物证据。
- 7 天保留期内的运行目录：即使未被文档指名也不删，历史不覆盖。
- 全部 Docker 镜像与 `cda-eda:*` 系列：`docs/scratch-retention.md`「既有镜像不重建、不清理」。
