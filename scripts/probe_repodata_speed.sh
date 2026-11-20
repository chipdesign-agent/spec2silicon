#!/usr/bin/env bash
# 测 conda-forge noarch repodata 的实际下载吞吐（判断哪个镜像可用）
set -uo pipefail
measure() {
    local name="$1" url="$2"
    local out
    out=$(curl -o /dev/null -sS -w 'code=%{http_code} bytes=%{size_download} speed=%{speed_download}B/s time=%{time_total}s' \
        --max-time 90 "$url" 2>&1)
    printf '%-10s %s\n' "$name" "$out"
}
measure "tuna" "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge/noarch/repodata.json.zst"
measure "nju"  "https://mirror.nju.edu.cn/anaconda/cloud/conda-forge/noarch/repodata.json.zst"
