#!/usr/bin/env bash
# Phase 1.1 回归收口：单元全量 + storage_docker 集成按 Phase 1 已验证的三批次
# 分片，外加本轮新增的成员授权批次。原因同 P3/P4：同一进程里串行建/拆隔离
# MySQL 容器会把 60 秒就绪窗口压穿，这是本机基础设施边界，不放宽窗口。
# 每个批次都落 junitxml，便于统计“失败文件数 / 失败用例数 / 跨批次重复失败数”。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
export CDA_STORAGE_IT=1
export PATH="$HOME/.local/eda/bin:$HOME/.local/bin:$PATH"
export CHIPDESIGN_EDA_PREFIX="$HOME/.local/eda"
PY=/home/aw/.venvs/cda/bin/python

run() {
  local label="$1"
  local xml="$2"
  shift 2
  echo "=== ${label} start $(date -u +%FT%TZ)"
  "$PY" -m pytest "$@" -q -p no:cacheprovider --junitxml="$xml" 2>&1 | tail -12
  echo "=== ${label} end   $(date -u +%FT%TZ)"
  sleep 5
}

# r0: 单元全量（集成批次不含 -m storage_docker 的单测侧）
run r0-unit scratch/r11-r0-unit.xml tests/unit

# r1: Phase 1 批次一同款分组
run r1-it scratch/r11-r1-it.xml \
  tests/integration/test_draft_assets_mysql.py \
  tests/integration/test_ide_design_api_mysql.py \
  tests/integration/test_design_api_mysql.py \
  tests/integration/test_design_lifecycle_mysql.py \
  tests/integration/test_verification_tasks_mysql.py \
  tests/integration/test_simulator_profiles_mysql.py \
  tests/integration/test_service_token_quota_mysql.py \
  tests/integration/test_workflow_canvas_mysql.py \
  -m storage_docker

# r2: Phase 1 批次二同款分组
run r2-it scratch/r11-r2-it.xml \
  tests/integration/test_eda_executions_mysql.py \
  tests/integration/test_unified_reports_mysql.py \
  tests/integration/test_unified_published_dispatch_mysql.py \
  tests/integration/test_run_binding_mysql.py \
  tests/integration/test_run_input_pin_mysql.py \
  tests/integration/test_patch_lineage_mysql.py \
  tests/integration/test_debug_execution_mysql.py \
  tests/integration/test_verification_plan_mysql.py \
  tests/integration/test_design_diff_mysql.py \
  tests/integration/test_asset_migrations_mysql.py \
  tests/integration/test_providers_api_mysql.py \
  tests/integration/test_settings_api_mysql.py \
  -m storage_docker

# r3: Phase 1 批次三同款分组
run r3-it scratch/r11-r3-it.xml \
  tests/integration/test_api_http.py \
  tests/integration/test_api_fail_closed.py \
  tests/integration/test_run_store_mysql.py \
  tests/integration/test_orfs_run_store_mysql.py \
  tests/integration/test_settings_store_mysql.py \
  tests/integration/test_llm_providers_mysql.py \
  -m storage_docker

# r4: 本轮新增的成员授权 / 门禁批次
run r4-it scratch/r11-r4-it.xml \
  tests/integration/test_workspace_sharing_mysql.py \
  tests/integration/test_ide_migration_preview_mysql.py \
  -m storage_docker

echo "=== all done $(date -u +%FT%TZ)"
docker ps --format '{{.Names}} {{.Status}}' | head -8
