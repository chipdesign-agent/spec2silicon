#!/usr/bin/env bash
# Phase 1.2 回归收口：沿用 Phase 1.1 的批次分组（r1..r4），把本轮新增的
# 三个 MySQL 文件放进 r4，保证与基线口径可比。
# 单元全量已在 scratch/p12-f-unit.xml 单独落盘，这里不重复跑。
# 批次化的原因（Phase 1.1 已记录）：同一进程串行建/拆隔离 MySQL 容器会把 60 秒
# 就绪窗口压穿，属本机基础设施边界，不放宽窗口、不据此声称通过。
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

run p1-it scratch/p12-p1-it.xml \
  tests/integration/test_draft_assets_mysql.py \
  tests/integration/test_ide_design_api_mysql.py \
  tests/integration/test_design_api_mysql.py \
  tests/integration/test_design_lifecycle_mysql.py \
  tests/integration/test_verification_tasks_mysql.py \
  tests/integration/test_simulator_profiles_mysql.py \
  tests/integration/test_service_token_quota_mysql.py \
  tests/integration/test_workflow_canvas_mysql.py \
  -m storage_docker

run p2-it scratch/p12-p2-it.xml \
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

run p3-it scratch/p12-p3-it.xml \
  tests/integration/test_api_http.py \
  tests/integration/test_api_fail_closed.py \
  tests/integration/test_run_store_mysql.py \
  tests/integration/test_orfs_run_store_mysql.py \
  tests/integration/test_settings_store_mysql.py \
  tests/integration/test_llm_providers_mysql.py \
  -m storage_docker

# r4 的同类分组 + 本轮 Phase 1.2 新增/相关的四个文件
run p4-it scratch/p12-p4-it.xml \
  tests/integration/test_workspace_sharing_mysql.py \
  tests/integration/test_ide_migration_preview_mysql.py \
  tests/integration/test_workspace_discovery_mysql.py \
  tests/integration/test_workspace_visibility_idempotency_mysql.py \
  tests/integration/test_space_projection_consistency_mysql.py \
  -m storage_docker

echo "=== all done $(date -u +%FT%TZ)"
docker ps --format '{{.Names}} {{.Status}}' | head -8
