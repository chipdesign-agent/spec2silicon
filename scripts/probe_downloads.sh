#!/usr/bin/env bash
# 探测可用的下载通道（只报告真实 HTTP 状态码，不做任何"应该可用"的推测）
set -uo pipefail

probe() {
    local name="$1" url="$2"
    local code
    code=$(curl -o /dev/null -sS -w '%{http_code} %{size_download}' --max-time 25 -r 0-1024 "$url" 2>&1)
    printf '%-28s %s\n' "$name" "$code"
}

probe "micro.mamba.pm"      "https://micro.mamba.pm/api/micromamba/linux-64/latest"
probe "tuna github-release" "https://mirrors.tuna.tsinghua.edu.cn/github-release/mamba-org/micromamba/LatestRelease/micromamba-linux-64.tar.bz2"
probe "ustc conda-forge"    "https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge/linux-64/repodata.json"
probe "ustc pypi simple"    "https://mirrors.ustc.edu.cn/pypi/simple/cocotb/"
probe "tuna pypi simple"    "https://pypi.tuna.tsinghua.edu.cn/simple/cocotb/"
probe "aliyun conda"        "https://mirrors.aliyun.com/anaconda/cloud/conda-forge/linux-64/repodata.json"
