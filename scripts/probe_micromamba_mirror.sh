#!/usr/bin/env bash
# 探测 micromamba conda 包在各镜像上的可下载性
set -uo pipefail
PKG="micromamba-2.9.0-0.tar.bz2"
probe() {
    local name="$1" url="$2"
    local out
    out=$(curl -o /dev/null -sS -w 'code=%{http_code} bytes=%{size_download}' \
        --max-time 60 -r 0-2048 "$url" 2>&1)
    printf '%-22s %s\n' "$name" "$out"
}
probe "ustc"    "https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
probe "tuna"    "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
probe "bfsu"    "https://mirrors.bfsu.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
probe "nju"     "https://mirror.nju.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
probe "sjtu"    "https://mirror.sjtu.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
probe "ustc-UA" "https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge/linux-64/$PKG"
