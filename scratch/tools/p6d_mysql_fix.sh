#!/usr/bin/env bash
# P6-d：定向复跑刚才两条真实缺口的修复。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
export CDA_STRICT_CI=1 CDA_STORAGE_IT=1
PY=/home/aw/.venvs/cda/bin/python
echo "### asset_migrations (CHECKPOINTED 扩尾批) ###"
"$PY" -m pytest tests/integration/test_asset_migrations_mysql.py -q -p no:cacheprovider 2>&1 | tail -n 25
echo "### draft_assets (identity2 断言改写) ###"
"$PY" -m pytest "tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild" \
  -q -p no:cacheprovider 2>&1 | tail -n 25
