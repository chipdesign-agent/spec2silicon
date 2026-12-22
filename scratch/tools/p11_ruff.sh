#!/usr/bin/env bash
# 用本地 uv 缓存里的 ruff 可执行文件跑门禁（网络不可用时不假装检查通过）。
set -u
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
for candidate in $(find /home/aw/.cache/uv -type f -name ruff -perm -u+x 2>/dev/null); do
    version=$("$candidate" --version 2>/dev/null)
    echo "candidate=$candidate -> $version"
    case "$version" in
        *0.17.6*) RUFF="$candidate" ;;
    esac
done
if [ -z "${RUFF:-}" ]; then
    echo "RUFF_0.17.6_NOT_AVAILABLE_LOCALLY"
    exit 3
fi
echo "== $RUFF check app tests =="
"$RUFF" check app tests 2>&1 | tail -6
echo "ruff_rc=${PIPESTATUS[0]}"
echo "== 新增/改动文件单独检查 =="
"$RUFF" check examples scratch/tools/p11_wave_evidence.py \
    scratch/tools/p11_db_rows.py scratch/tools/p11_window_cover.py \
    scratch/tools/p11_flaky_probe.py scratch/tools/p11_baseline_head.py \
    scratch/tools/p11_window_probe.py scratch/tools/p11_waveform_ref.py 2>&1 | tail -8
