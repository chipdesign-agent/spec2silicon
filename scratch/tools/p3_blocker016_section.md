
---

## BLOCKER-016：`storage_docker` 集成全量同进程串行跑会把隔离 MySQL 的 60 秒就绪窗口压穿

| 项 | 内容 |
|---|---|
| 发现时间 | 2026-12-05（双画布 P3 收口，计划 §P3 集成条款） |
| 类型 | **Environment Blocker**（本机 Docker 供给能力，非产品缺陷） |
| 状态 | **OPEN**（有可复现绕行：分片跑；**未放宽就绪窗口，未把超时判为通过**） |
| 现象 | `CDA_STORAGE_IT=1 pytest tests/integration -m storage_docker -q` 单进程串行跑完整集成目录时，出现 **24 个 `INFRA_FAULT: 隔离 MySQL 容器在 60 秒内未就绪` + 2 个连带失败**。失败信息来自 `tests/support/unified_mysql.py` 的容器等待循环，与被测代码无关 |
| 定界证据 | 同一天把同一批文件按容器亲和度分五片（`scratch/p3_it_shards.sh`）后：b1 **21 passed** 125.59s、b2 **34 passed** 67.59s、b3 32 passed + 1 `INFRA_FAULT`、b4 **26 passed** 27.52s、b5 **29 passed** 130.23s；b3 里失败的 `tests/integration/test_ide_migration_preview_mysql.py` 单跑 **1 passed** 16.19s（`out/it-b3-rerun.txt`）。即：**同一片里剩下的用例全绿、失败文件单独跑立刻通过** → 判定为容器争用而非产品回归 |
| 根因（观测到的，不含推断） | 一次性隔离实例每个用例都要 `docker run` 一套 MySQL/MinIO 并在 60 秒内等到健康；本机同时还有验收栈常驻容器（分片输出末尾可见 `cda-uni-{mysql,minio}-*`、`cda-storage-{mysql,minio}` 均 `Up 14 hours`）。串行创建/销毁累积到一定数量后就绪时间超过窗口 |
| 绕行 | 用 `scratch/p3_it_shards.sh` 分片跑（五片，逐片打印耗时），并把结果按片记录；`PROGRESS.md` 的 P3 验证表已按片写真实数字 |
| 明确禁止 | 不得为了让全量绿而：放宽 `unified_mysql.py` 的 60 秒就绪常量、把 `INFRA_FAULT` 降级为 skip 后当作通过、或用单元测试冒充该集成证据 |
| 解除条件 | 满足任一即可复核关闭：（a）集成夹具改为复用池化实例/并发安全供给，使单进程全量跑稳定绿；（b）CI 侧按片并行执行且每片有明确归属，全量口径由分片拼合；关闭时需重跑分片与全量各一次并把真实计数写回本条 |
| 记账说明 | 2026-12-05 该边界本应立为本文件的一条 BLOCKER，但当时 `BLOCKERS.md` 处于 IDE 待审改动状态、写入被工具拒绝，因此只记在 `PROGRESS.md:360` 与留痕段（见该节“该边界本应单立为 `BLOCKER-015`”一句）。编号 `BLOCKER-015` 此后被「计划 P5 外部验收门禁」占用，故本条按下一个空闲编号登记为 **BLOCKER-016**；`PROGRESS.md` 相应位置已加指向本条的更正 |
| 关联 | `PROGRESS.md` P3 节“边界”第 6 条与留痕；`tests/support/unified_mysql.py`；`scratch/p3_it_shards.sh`、`scratch/p3_it_shards.out`、`out/it-b3-rerun.txt`；`BLOCKER-002`/`005`（同为 Docker 侧环境边界） |
