#!/usr/bin/env bash
# Phase 1.2 回归：HEAD 基线交叉验证。
# 只把本轮改过的两个后端文件临时换成 HEAD 版本，复跑当前失败的 4 条集成用例，
# 跑完立刻从已校验 md5 的备份还原。备份缺失或还原不一致都要以非零码退出。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export CDA_STORAGE_IT=1
PY=/home/aw/.venvs/cda/bin/python
BK=scratch/p12-bkp
SS=app/persistence/space_store.py
AP=app/api/v3/app.py
SS_WANT=26aafc6ba4185b0b1264aa6b2af0c223
AP_WANT=295c8e5faa0258520b3387c608b0e3bc

restore() {
  cp -f "$BK/space_store_c.py" "$SS"
  cp -f "$BK/app.py" "$AP"
  local got_ss got_ap
  got_ss=$(md5sum "$SS" | cut -d' ' -f1)
  got_ap=$(md5sum "$AP" | cut -d' ' -f1)
  echo "restored: $got_ss / $got_ap"
  if [ "$got_ss" != "$SS_WANT" ] || [ "$got_ap" != "$AP_WANT" ]; then
    echo "FATAL: 还原后 md5 不匹配，请立即人工检查"
    exit 9
  fi
  echo "restore verified"
}
trap restore EXIT

[ -f "$BK/space_store_c.py" ] && [ -f "$BK/app.py" ] || { echo "FATAL: 缺少备份"; exit 8; }

git show "HEAD:$SS" > /tmp/p12_ss_head.py || exit 7
git show "HEAD:$AP" > /tmp/p12_app_head.py || exit 7
cp /tmp/p12_ss_head.py "$SS"
cp /tmp/p12_app_head.py "$AP"
echo "=== 已切到 HEAD 版本 ==="
md5sum "$SS" "$AP"

"$PY" -m pytest \
  "tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild" \
  "tests/integration/test_asset_migrations_mysql.py::test_ddl_checkpoint_recovery_every_new_statement" \
  "tests/integration/test_asset_migrations_mysql.py::test_marker_write_crash_and_global_lock" \
  "tests/integration/test_asset_migrations_mysql.py::test_partial_wrong_shape_is_not_adopted" \
  -q -p no:cacheprovider --junitxml=scratch/p12-head-baseline.xml 2>&1 | tail -8
