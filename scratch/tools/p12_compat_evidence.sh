#!/bin/bash
# 取证：COMPAT.md §12 登记所需的环境原始输出（版本行、digest、磁盘、PDK checksum）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
RUN=${1:-run-20261213T131438Z-e1884e476ed84e4d88e4a5a4992daaca}
SYNTH=${2:-run-20261213T125217Z-42518f816f1049b28accf2119a75d194}
A="$REPO/artifacts/$RUN"
cd "$REPO" || exit 1

echo "########## environment.json（后端 run 的真实探测回执） ##########"
~/.venvs/cda/bin/python - "$A" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
env = next((root / "environment" / "v0001").glob("*.json"))
d = json.loads(env.read_text("utf-8"))
for tool, item in d.items():
    print(f"--- {tool} ---")
    for key in ("status", "tool", "version", "reason", "captured_at"):
        if item.get(key) not in (None, "", []):
            print(f"  {key} = {item[key]}")
    raw = item.get("raw_output") or ""
    for line in str(raw).splitlines()[:6]:
        print(f"  | {line}")
iso = next((root / "isolation" / "v0001").glob("*.json"), None)
if iso:
    print("--- isolation ---")
    print(json.dumps(json.loads(iso.read_text("utf-8")), ensure_ascii=False)[:600])
PY

echo "########## docker 镜像标识 ##########"
docker image inspect cda-eda:phase12-demo \
  --format 'Id={{.Id}}
Created={{.Created}}
Architecture={{.Architecture}}/{{.Os}}
Env={{range .Config.Env}}{{println .}}{{end}}'
echo "--- 基础镜像标签 ---"
docker image inspect cda-eda:phase12-demo --format '{{.Config.Image}} | repoTags={{.RepoTags}}'

echo "########## 宿主磁盘（scratch 所在文件系统） ##########"
df -B1 /home/aw/cda-orfs-work
df -h /home/aw/cda-orfs-work

echo "########## PDK 输入真实 checksum ##########"
sha256sum scratch/pdk/ihp-sg13g2/sg13g2.xml 2>/dev/null | head -1
ls -la scratch/pdk/ihp-sg13g2 | head -12

echo "########## 综合 run 的关键数值 ##########"
~/.venvs/cda/bin/python - <<'PY'
import json
d = json.load(open("out/p12_synth.json"))
for k in ("status", "run_id", "top", "cells", "area", "area_unit", "isolation", "signoff"):
    print(f"  {k} = {d.get(k)}")
ev = d.get("evidence") or {}
print("  evidence keys =", len(ev))
for k in ("cells", "area"):
    if k in ev:
        print(f"    {k}: {ev[k]['artifact']['filename']}:{ev[k]['line']} {ev[k]['text']!r}")
PY
