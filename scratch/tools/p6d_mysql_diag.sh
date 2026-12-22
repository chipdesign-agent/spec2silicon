#!/usr/bin/env bash
# P6-d：逐条定位 MySQL 集成的 24 个 error 与 4 个 failure，只看首个原因。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
export CDA_STRICT_CI=1 CDA_STORAGE_IT=1
PY=/home/aw/.venvs/cda/bin/python
echo "### ide_design_api (fixture error) ###"
"$PY" -m pytest "tests/integration/test_ide_design_api_mysql.py::test_design_list_filters_sorts_and_signs_cursor" \
  -q -p no:cacheprovider 2>&1 | tail -n 30
echo "### asset_migrations (failure 1) ###"
"$PY" -m pytest "tests/integration/test_asset_migrations_mysql.py::test_marker_write_crash_and_global_lock" \
  -q -p no:cacheprovider 2>&1 | tail -n 25
echo "### draft_assets (failure 1) ###"
"$PY" -m pytest "tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild" \
  -q -p no:cacheprovider 2>&1 | tail -n 25
