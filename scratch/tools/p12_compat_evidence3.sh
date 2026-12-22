#!/bin/bash
# 取证：镜像内 netlistsvg 等可选工具的真实状态 + 后端执行的 argv/exit/duration。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
RUN=$(~/.venvs/cda/bin/python -c \
  "import json;print(json.load(open('out/p12_backend.json'))['run_id'])")
A="$REPO/artifacts/$RUN"
echo "backend run = $RUN"

echo "########## 可选工具真实状态（容器内 which/--version） ##########"
docker run --rm --network=none --entrypoint sh cda-eda:phase12-demo -c '
for c in netlistsvg openroad klayout yosys sby z3 boolector; do
  if command -v "$c" >/dev/null 2>&1; then
    printf "%-12s PATH=%s\n" "$c" "$(command -v "$c")"
  else
    printf "%-12s NOT_FOUND\n" "$c"
  fi
done
echo "--- 版本行 ---"
yosys -V 2>&1 | head -1
openroad -version 2>&1 | head -1
klayout -v 2>&1 | head -1
'
echo "docker_rc=$?"

echo "########## 后端 openroad_execution 回执 ##########"
~/.venvs/cda/bin/python - "$A" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
for name in ("openroad_execution", "gds_execution"):
    p = next((root / name / "v0001").glob("*.json"), None)
    if not p:
        print(f"--- {name}: 缺失 ---")
        continue
    d = json.loads(p.read_text("utf-8"))
    print(f"--- {name} ---")
    print("  command_key =", d.get("command_key"))
    print("  exit_code =", d.get("exit_code"), "timed_out =", d.get("timed_out"),
          "duration_s =", round(d.get("duration_s") or 0, 3))
    print("  tail argv =", d.get("argv", [])[-6:])
PY

echo "########## 后端 report_flow.rpt / report_gds.rpt 原文 ##########"
cat "$A"/report_flow_rpt/v0001/report_flow.rpt
echo "-----"
cat "$A"/report_gds_rpt/v0001/report_gds.rpt
echo "-----"
cat "$A"/report_area_rpt/v0001/report_area.rpt
