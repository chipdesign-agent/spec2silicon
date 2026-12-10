#!/usr/bin/env bash
# 只读探测：让应用回落到默认链路（本地开发者凭据 + 仓库 .env），再核对三 profile schema。
# 不做任何 DDL，不回显凭据值。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
unset CHIPDESIGN_ENV_FILE
PY="$HOME/.venvs/cda/bin/python"

echo "--- 非敏感配置项"
python3 - <<'PY'
import re
from pathlib import Path
keys = ("CDA_STORAGE_BACKEND", "CDA_MYSQL_PROFILE", "CDA_MYSQL_MAIN_DATABASE",
        "CDA_MYSQL_TEST_DATABASE", "CDA_MYSQL_SCRATCH_DATABASE",
        "CDA_MINIO_ENDPOINT", "CDA_MINIO_TEST_BUCKET", "CDA_MYSQL_MAIN_HOST",
        "CDA_MYSQL_TEST_HOST", "CDA_MYSQL_TABLE")
text = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/.env").read_text(encoding="utf-8")
for line in text.splitlines():
    m = re.match(r"^(%s)=(.*)$" % "|".join(keys), line.strip())
    if m:
        print(f"{m.group(1)}={m.group(2)}")
PY

for profile in main test scratch; do
  echo "--- schema-dry-run $profile"
  "$PY" -m app.persistence.migrate schema-dry-run --profile "$profile" 2>&1 | tail -8
done
