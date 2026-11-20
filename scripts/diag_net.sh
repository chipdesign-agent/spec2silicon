#!/usr/bin/env bash
# 临时诊断：在 USTC conda-forge current_repodata 中定位 micromamba 包
set -uo pipefail

PY="$HOME/.venvs/cda/bin/python"
BASE="https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge/linux-64"

echo "== 下载 current_repodata.json (USTC)"
curl -sS --max-time 240 -o /tmp/cf_ustc.json "$BASE/current_repodata.json" || exit 1
ls -l /tmp/cf_ustc.json

"$PY" - <<'PY'
import json
data = json.load(open("/tmp/cf_ustc.json"))
conda_pkgs = data.get("packages.conda", {})
bz2_pkgs = data.get("packages", {})
print("packages.conda:", len(conda_pkgs), " packages(tar.bz2):", len(bz2_pkgs))
for want in ("micromamba", "verilator", "gxx_linux-64", "make", "python", "perl", "zstandard"):
    hits = sorted(n for n in list(conda_pkgs) + list(bz2_pkgs) if n.split("-")[0] == want)
    print(f"{want:14s} -> {len(hits)}；例如 {hits[:4]}")
PY
