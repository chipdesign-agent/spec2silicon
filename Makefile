# 仓库根 Makefile：统一入口（日常与 CI 都走这里，避免命令散落在文档里）。
#
#   make test         单元测试（不需要 EDA；CI 最短路径）
#   make strict       CI 严格模式：warnings 视为错误 + 任何 skip 都算失败
#   make verify       ruff + strict + examples/fifo 真实仿真（结论由 results.xml 计数判定）
#   make mutants      Phase 8b 突变战役（自己跑真实仿真，不进 verify 默认链）
#   make docker-stress 资源类压测（C-5a/b/c）；默认 pytest / verify 不跑
#   make serve        启动 HTTP API（默认 127.0.0.1:8000，工具/隔离状态见 /health）
#
# Python 选择优先级：make PYTHON=/path/to/python > 环境变量 CHIPDESIGN_PYTHON > python3。
# 项目依赖（pydantic / langgraph / pytest）只在项目 venv 里，例如
#   make verify PYTHON=~/.venvs/cda/bin/python
#
# EDA 镜像与隔离（Phase E1 补充说明）：
#   docker 相关用例通过环境变量 EDA_DOCKER_IMAGE 注入镜像名（app/runtime/isolation.py）。
#   Phase E1.5 起本文件固定默认镜像并 export（见下方 EDA_DOCKER_IMAGE）；
#   6.5/6.8 已清理，现与 docker/app.compose.yml 统一为 cda-eda:6.9。
#   要换镜像直接命令行覆盖：EDA_DOCKER_IMAGE=cda-eda:x.y make verify。
#   注意：app/runtime/isolation.py 本身**没有**代码内默认值——没设置就不猜。直接调用
#   pytest（不经 make）且未设置该变量时，require=True 的 docker 用例会 fail-closed 失败，
#   这是设计行为，不是回归。
#   tests/integration/test_docker_isolation.py 里另有一个 DEFAULT_IMAGE 常量，Phase E1.5 起
#   已改为 cda-eda:6.9。镜像不存在或 daemon 不可达一律以 InfrastructureFault（退出码 69）
#   失败，不会静默 skip；唯一允许跳过的开关是 CDA_SKIP_DOCKER_TESTS=1，且会在会话结尾
#   打印“本次未执行隔离测试”的横幅。

PYTHON ?= $(if $(CHIPDESIGN_PYTHON),$(CHIPDESIGN_PYTHON),python3)
PYTEST := $(PYTHON) -m pytest
#: CI 严格模式开关：由 tests/conftest.py 读取，跳过任何用例都会让整轮失败
STRICT_ENV := CDA_STRICT_CI=1

#: docker 用例使用的沙箱镜像（Phase E1.5 固定；命令行可覆盖）
EDA_DOCKER_IMAGE ?= cda-eda:6.9
export EDA_DOCKER_IMAGE

.DEFAULT_GOAL := help
.NOTPARALLEL:
.PHONY: help test strict lint verify docker-stress fifo fifo-verify p55-gate serve mutants mutants-docker \
	bench-e1 compare-models cirfix-adapt cirfix-validate clean-scratch synth formal backend eda-probe \
	v2-report v2-export \
	web-install web-dev web-build web-typecheck web-test \
	storage-env storage-check storage-up storage-status storage-logs storage-down storage-purge storage-it \
	mutation-it \
	schema-apply schema-verify db-init db-reset minio-init minio-clear test-mysql \
	archive-sqlite archive-verify storage-migrate storage-verify storage-reindex

# 旧 v2 执行目标已退役；仅保留显式 Scope 的历史只读入口。
V2_RUN_ID ?=
V2_TENANT ?=
V2_PROJECT ?=
V2_WORKSPACE ?=
V2_OWNER ?=
V2_OUTPUT ?=
V2_VERSION ?=
V2_HISTORY_PY := "$(PYTHON)" -m scripts.read_v2_history

# 新 EDA 目标仅按需调用，不加入 verify；新镜像与 PDK 配置须显式提供。
EDA_TOP ?= fifo
EDA_RTL ?= examples/$(EDA_TOP)/rtl/$(EDA_TOP).sv
FORMAL_TASK ?= fifo_all
PDK_CONFIG ?=

synth:
	"$(PYTHON)" scratch/tools/eda.py synth --top "$(EDA_TOP)" --rtl "$(EDA_RTL)"

formal:
	"$(PYTHON)" scratch/tools/eda.py formal "$(FORMAL_TASK)" --probe-first

backend:
	$(if $(PDK_CONFIG),,$(error backend 必须指定 PDK_CONFIG，且配置 PDK_ROOT))
	"$(PYTHON)" scratch/tools/eda.py backend --top "$(EDA_TOP)" --rtl "$(EDA_RTL)" --pdk-config "$(PDK_CONFIG)"

eda-probe:
	"$(PYTHON)" scratch/tools/eda.py probe --compat

# 默认只显示白名单；实际清理另用持久化工具逐项授权。
clean-scratch:
	"$(PYTHON)" scratch/tools/clean_scratch.py --dry-run

help:
	@echo "make synth / formal / backend / eda-probe  演示级 EDA，独立 scratch，默认 Docker；不进入 verify"
	@echo "make test         单元测试（不需要 EDA）"
	@echo "make lint         ruff 静态检查（uv 工具缓存，0.17.5；不进项目 venv）"
	@echo "make strict       CI 严格模式（warnings→error，skip→失败）"
	@echo "make verify       ruff + strict + FIFO 真实仿真 + Phase 5.5 门禁（replay 基准）"
	@echo "make docker-stress 资源类压测（fork/OOM/死循环），单独执行"
	@echo "make mutants     Phase 8b 突变战役（默认 8 并发，真跑每个突变体）"
	@echo "make fifo         只跑 FIFO golden 仿真"
	@echo "make p55-gate     只跑 Phase 5.5 门禁（确定性校验 + replay 基准）"
	@echo "make serve        启动 HTTP API（CHIPDESIGN_API_HOST/PORT 可覆盖）"
	@echo "make v2-report / v2-export  显式 Scope 读取旧历史报告与 ZIP（须 V2_RUN_ID/V2_TENANT/V2_PROJECT/V2_WORKSPACE/V2_OWNER）"
	@echo "make web-install / web-dev / web-build / web-typecheck / web-test  v2 前端控制台（需 Node >= 20，不进 verify）"
	@echo "make storage-env / storage-up / storage-status / storage-down  MySQL + MinIO（WSL ext4 数据根）"
	@echo "make db-init PROFILE=test   显式应用 schema 并创建带硬配额的 test 桶"
	@echo "make schema-apply / schema-verify / db-reset  显式存储管理（main 不提供 reset/force）"
	@echo "make archive-sqlite / archive-verify  旧 SQLite 只读归档与校验（不导入、不删除源库）"
	@echo "make storage-it / test-mysql  真实 MySQL/MinIO 集成验收（不可用退出 69，不 skip）"
	@echo "make mutation-it  enhanced-v1 真实变异战役（36 次编译+仿真，不进 verify）"
	@echo "make storage-verify / storage-migrate / storage-reindex  历史产物三方比对与迁移（PURGE=1 删本地缓存）"
	@echo "make bench-e1     Phase E1 评测（E1_DATASET/E1_MODEL/E1_MODE/E1_RUNS 可覆盖）"
	@echo "make compare-models  把 out/BENCH_*.json 汇总成 out/E1_COMPARE.md"
	@echo "make cirfix-adapt / cirfix-validate  CirFix 子集生成与双向验证"
	@echo "PYTHON 默认 python3；可用 make PYTHON=... 或 CHIPDESIGN_PYTHON 覆盖"
	@echo "docker 用例需 EDA_DOCKER_IMAGE=cda-eda:6.9；未设置时 fail-closed 失败是预期行为"

test:
	$(PYTEST) tests/unit -q

# 静态检查：ruff 走 uv 工具缓存（当前 0.17.5），**不装进项目 venv**。
# 这样 ruff 版本与 requirements.lock / COMPAT 的运行时锁定解耦，CI 也不必多一份依赖；
# wheel 已在 uv 缓存里，--offline 保证不会因为没网而静默跳过检查。
# 换版本：uv tool run --offline ruff==X.Y.Z check ...
RUFF ?= uv tool run --offline ruff
LINT_PATHS ?= app tests
lint:
	$(RUFF) check $(LINT_PATHS)

# -W error：任何 warning 直接失败（先跑一遍看是不是自己的告警，历史记录见 Git 中的 PROGRESS.md Phase 3.5）
strict:
	$(STRICT_ENV) $(PYTEST) tests -q -W error -p no:cacheprovider

fifo:
	"$(PYTHON)" scripts/run_fifo_sim.py --expected-tests 7

fifo-verify:
	"$(PYTHON)" scripts/run_fifo_sim.py --expected-tests 7

# Phase 5.5 门禁：确定性校验（补丁/canary/归因/闸门）+ 红线 checksum + replay 基准。
# live 指标只进报告（out/BENCH_DEBUG.json），不进这里：它随模型与当次采样漂移。
# 录制目录可用 make p55-gate P55_RECORD_DIR=... 覆盖。
P55_RECORD_DIR ?= $(CURDIR)/out/records-p55-live
# Phase E1.7：门禁基线固定为补丁契约 1.0（v1 冻结录制：strict 为一条 30% 规则）；
# soft 口径（契约 2.0）的 replay / live 证据单独放在 out/e17c/，不混进门禁数字。
# 口径只注入 p55-gate 阶段（scripts/verify.py 读 P55_CONTRACT_MODE），不挂全局：
# pytest 里有“默认口径是 soft”的断言，全局 CONTRACT_MODE 会让它们假失败。
# 需要临时用 soft 跑门禁：make verify P55_CONTRACT_MODE=soft P55_RECORD_DIR=...
P55_CONTRACT_MODE ?= strict
p55-gate:
	$(STRICT_ENV) CONTRACT_MODE=$(P55_CONTRACT_MODE) $(PYTHON) scripts/p55_gate.py --record-dir "$(P55_RECORD_DIR)"

verify:
	$(PYTHON) scripts/verify.py --python "$(PYTHON)" --record-dir "$(P55_RECORD_DIR)"
# verify 第一阶段就是 lint（scripts/verify.py 的 lint 阶段），因此“风格未收敛”会直接
# 失败在十几秒处，而不是等 docker 仿真跑完；命令用 CDA_VERIFY_RUFF 覆盖，默认同 RUFF。

# Phase 6.6：资源类压测单独执行（默认 pytest / make verify 不跑，避免把引擎打挂）。
# 每个压测用例前后都做 daemon 健检 + `docker ps -q` 残留检查；daemon 掉线以退出码 69
# （INFRA_FAULT）结束，与断言失败区分。
docker-stress:
	$(STRICT_ENV) CDA_DOCKER_STRESS=1 $(PYTEST) tests/integration/test_docker_isolation.py \
		-q -m docker_stress -p no:cacheprovider

# Phase 8b：变异测试。**故意不挂进 verify**：全量 239 个突变体每个都要真编译一次，
# 属于按需执行的基准，而不是提交前的默认关卡。产物：bench/mutants/truth.json（语料）
# 与 bench/mutants/report.json（分层检出率、丢弃原因、耗时）。
MUTANT_JOBS ?= 8
mutants:
	$(PYTHON) -m bench.mutants.campaign --jobs $(MUTANT_JOBS)

# Phase 8b：在 cda-eda 沙箱内抽检（验证容器与宿主的检出判定一致）。
mutants-docker:
	$(PYTHON) -m bench.mutants.docker_sample

# Phase 6：HTTP API。默认只监听回环地址；隔离状态每次运行重新探测，不缓存成"已隔离"。
serve:
	$(PYTHON) scripts/serve_api.py

# 旧 v2 历史只读：Scope 必须显式提供，CLI 不做文件名或设计名推断。
v2-report:
	$(if $(V2_RUN_ID),,$(error v2-report 必须指定 V2_RUN_ID=<run_id>))
	$(if $(V2_TENANT),,$(error v2-report 必须指定 V2_TENANT=<tenant>))
	$(if $(V2_PROJECT),,$(error v2-report 必须指定 V2_PROJECT=<project>))
	$(if $(V2_WORKSPACE),,$(error v2-report 必须指定 V2_WORKSPACE=<workspace>))
	$(if $(V2_OWNER),,$(error v2-report 必须指定 V2_OWNER=<user:|service:subject>))
	$(V2_HISTORY_PY) report --tenant "$(V2_TENANT)" --project "$(V2_PROJECT)" \
		--workspace "$(V2_WORKSPACE)" --owner "$(V2_OWNER)" --run-id "$(V2_RUN_ID)"

v2-export:
	$(if $(V2_RUN_ID),,$(error v2-export 必须指定 V2_RUN_ID=<run_id>))
	$(if $(V2_TENANT),,$(error v2-export 必须指定 V2_TENANT=<tenant>))
	$(if $(V2_PROJECT),,$(error v2-export 必须指定 V2_PROJECT=<project>))
	$(if $(V2_WORKSPACE),,$(error v2-export 必须指定 V2_WORKSPACE=<workspace>))
	$(if $(V2_OWNER),,$(error v2-export 必须指定 V2_OWNER=<user:|service:subject>))
	$(if $(V2_OUTPUT),,$(error v2-export 必须指定 V2_OUTPUT=<尚不存在的输出文件>))
	$(V2_HISTORY_PY) export --tenant "$(V2_TENANT)" --project "$(V2_PROJECT)" \
		--workspace "$(V2_WORKSPACE)" --owner "$(V2_OWNER)" --run-id "$(V2_RUN_ID)" \
		--output "$(V2_OUTPUT)" $(if $(V2_VERSION),--version "$(V2_VERSION)",)

# ----------------------------------------------------------------------------
# v2 前端控制台（web/，React + Vite）。
# **不加入 verify**：CI 不应该为了跑 Python 测试而额外拉一份 Node 工具链。
# 也不依赖 Python venv：这些目标只调 npm，与 PYTHON 变量无关。
# 前置：Node >= 20；npm 缓存目录由 npm 自己决定（本次安装实测 registry 可达）。
WEB_DIR ?= web
WEB_NPM ?= npm
web-install:
	cd $(WEB_DIR) && $(if $(wildcard $(WEB_DIR)/package-lock.json),$(WEB_NPM) ci,$(WEB_NPM) install)

web-dev:
	cd $(WEB_DIR) && $(WEB_NPM) run dev

web-build:
	cd $(WEB_DIR) && $(WEB_NPM) run build

web-typecheck:
	cd $(WEB_DIR) && $(WEB_NPM) run typecheck

web-test:
	cd $(WEB_DIR) && $(WEB_NPM) test

# ----------------------------------------------------------------------------
# Phase 4：运行元数据 → MySQL，报告/产物字节 → MinIO。
# **不加入 verify**：真实存储集成测试必须显式选择 test profile。
# 凭据只在本机 docker/.env.storage（make storage-env 随机生成，.gitignore 已忽略）；
# 数据目录是 CDA_STORAGE_DATA_ROOT 下的 bind mount，必须位于 WSL ext4/原生 Linux。
STORAGE_COMPOSE ?= docker compose --env-file docker/.env.storage -f docker/storage.compose.yml
PROFILE ?= main
MIGRATE_PROFILE_ARGS = --profile "$(PROFILE)"
DB_INIT_ARGS = $(MIGRATE_PROFILE_ARGS) $(if $(filter main,$(PROFILE)),--allow-production,)
ARCHIVE_SOURCE ?= runs/v2/api.sqlite3

storage-env:
	"$(PYTHON)" scripts/gen_storage_env.py $(if $(CDA_STORAGE_DATA_ROOT),--data-root "$(CDA_STORAGE_DATA_ROOT)",)

storage-check:
	"$(PYTHON)" scripts/gen_storage_env.py --check

storage-up: storage-env
	$(STORAGE_COMPOSE) up -d
	$(STORAGE_COMPOSE) ps

storage-status:
	$(STORAGE_COMPOSE) ps

storage-logs:
	$(STORAGE_COMPOSE) logs --tail 100

storage-down:
	$(STORAGE_COMPOSE) stop

# 已禁用删卷入口；测试/演练重置统一走带名称守卫的 db-reset。
storage-purge:
	@echo "storage-purge 已禁用：不删除卷或数据目录；请使用 make db-reset PROFILE=test|scratch" >&2
	@exit 2

schema-apply:
	"$(PYTHON)" -m app.persistence.migrate schema-apply $(DB_INIT_ARGS)

schema-verify:
	"$(PYTHON)" -m app.persistence.migrate schema-verify $(MIGRATE_PROFILE_ARGS)

# 统一入口：schema-apply + 显式创建桶并写 MinIO 硬配额；只作用于指定 profile。
# main 还需要调用方显式提供 CDA_ALLOW_MAIN_DDL=1，代码不会代开生产开关。
db-init: storage-env
	"$(PYTHON)" -m app.persistence.migrate schema-apply $(DB_INIT_ARGS)
	$(MAKE) minio-init PROFILE="$(PROFILE)"

minio-init:
	$(STORAGE_COMPOSE) --profile manage run --rm -e CDA_MINIO_PROFILE="$(PROFILE)" minio-init

db-reset:
	"$(PYTHON)" -m app.persistence.migrate db-reset $(MIGRATE_PROFILE_ARGS)

minio-clear:
	"$(PYTHON)" -m app.persistence.migrate minio-clear $(MIGRATE_PROFILE_ARGS)

archive-sqlite:
	$(if $(ARCHIVE_OUTPUT),,$(error archive-sqlite 必须指定 ARCHIVE_OUTPUT=<尚不存在的目录>))
	"$(PYTHON)" -m app.persistence.migrate archive-sqlite "$(ARCHIVE_SOURCE)" "$(ARCHIVE_OUTPUT)"

archive-verify:
	$(if $(ARCHIVE),,$(error archive-verify 必须指定 ARCHIVE=<归档目录>))
	"$(PYTHON)" -m app.persistence.migrate archive-verify "$(ARCHIVE)" --source "$(ARCHIVE_SOURCE)"

# 历史产物迁移：把本地 artifacts/ 写入 MinIO + MySQL（本地降为可删缓存）。
# 需要 CDA_STORAGE_BACKEND=minio+mysql 与真实 MySQL/MinIO；.env 会被自动加载。
# 先跑 storage-verify 看三方差异，再 storage-migrate；确认后加 PURGE=1 删除本地缓存。
storage-migrate:
	"$(PYTHON)" -m app.storage.migrate import-local $(if $(PURGE),--purge-local,)

storage-verify:
	"$(PYTHON)" -m app.storage.migrate verify

storage-reindex:
	"$(PYTHON)" -m app.storage.migrate rebuild-index

# 真实容器验收：所有连接都由 tests/support/mysql_env.py 强制到 test profile。
# orfs_run_store 一并挂进来：platform_orfs_runs 的建表（unified_18）与 CAS 状态机
# 只有在真 MySQL 8.4 里跑过才算落地，单测层用的是记录型假库，盯不住 JSON 列精度与严格模式。
test-mysql:
	$(STRICT_ENV) CDA_STORAGE_IT=1 $(PYTEST) \
		tests/integration/test_storage_docker.py \
		tests/integration/test_run_store_mysql.py \
		tests/integration/test_storage_isolation.py \
		tests/integration/test_orfs_run_store_mysql.py \
		-q -p no:cacheprovider

storage-it: test-mysql
	"$(PYTHON)" scripts/storage_selftest.py

# P4-6d：enhanced-v1 独立变异的**真实执行**验收（每行都是真编译+真仿真）。
# **故意不挂进 verify**：一次 campaign =（1 控制 + 8 变换）× 4 suite ≈ 36 次仿真。
# 没有真 Verilator 时整模块 skip；STRICT_ENV 下 skip 会被判失败，不会静默变绿。
mutation-it:
	$(STRICT_ENV) CDA_MUTATION_IT=1 $(PYTEST) tests/integration/test_p4_real_mutation.py \
		-q -m mutation_real -p no:cacheprovider

# ----------------------------------------------------------------------------
# Phase E1：评测与对照（CirFix 子集 + 多模型）。**故意不挂进 verify**：
# 它要跑真实模型与大量仿真，属于按需执行的基准，而不是提交前的默认关卡。
# 默认 replay（无成本、不联网）；要花钱跑 live 必须显式 E1_MODE=live 并设上限。
E1_DATASET ?= mutants
E1_MODEL ?= $(if $(LLM_MODEL),$(LLM_MODEL),unset)
E1_MODE ?= replay
E1_RUNS ?= 1
E1_MAX_LIVE_CALLS ?= 60
bench-e1:
	$(PYTHON) scripts/bench_debug.py --dataset $(E1_DATASET) --mode $(E1_MODE) \
		--model "$(E1_MODEL)" --runs $(E1_RUNS) --max-live-calls $(E1_MAX_LIVE_CALLS)

compare-models:
	$(PYTHON) scripts/compare_models.py

cirfix-adapt:
	$(PYTHON) -m bench.cirfix.adapt

cirfix-validate:
	$(PYTHON) -m bench.cirfix.validate