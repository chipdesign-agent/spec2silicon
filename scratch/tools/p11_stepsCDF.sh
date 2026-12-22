#!/usr/bin/env bash
# Phase 11 §11.3-3 续：步骤 C（still_failing）、D（fixed + 基线更新）、F（只读比对 = 未变）。
# 注意：/mnt/c 上按相对路径启动 python 会偶发 FileNotFoundError（路径钩子 stat 失败），一律用绝对路径。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
export PYTHONPATH=$REPO
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
cd "$REPO" || exit 1

batch_of() { "$PY" "$REPO/scratch/tools/p11_batchid.py" "$1"; }
A=$(batch_of out/p11_stepA_golden.json)
B=$(batch_of out/p11_stepB_bug.json)
echo "A=$A B=$B"

show() {
  "$PY" "$REPO/scratch/tools/p11_show_compare.py" "$1" "$2"
}

echo "########## 步骤 C：同一 bug 再跑一批（与 B 比 → still_failing）##########"
timeout 1800 "$PY" "$REPO/scripts/regress.py" --design async_fifo --test-id visible --test-id hidden \
  --seed 20261112 --repeats 3 --rtl async_fifo=bugs/full_compare.sv --compare-batch "$B" \
  > out/p11_stepC_bug2.json 2> /tmp/p11_stepC.err
echo "regress_exit=$?  (1 = 有失败，符合预期)"
test -s /tmp/p11_stepC.err && { echo '-- stderr --'; head -6 /tmp/p11_stepC.err; }
show out/p11_stepC_bug2.json C

echo "########## 步骤 D：修复后（golden）批次（与 C 比 → fixed）+ 更新基线 ##########"
C=$(batch_of out/p11_stepC_bug2.json)
timeout 1800 "$PY" "$REPO/scripts/regress.py" --design async_fifo --test-id visible --test-id hidden \
  --seed 20261112 --repeats 3 --compare-batch "$C" --update-baseline \
  > out/p11_stepD_fixed.json 2> /tmp/p11_stepD.err
echo "regress_exit=$?  (0 = 无失败)"
test -s /tmp/p11_stepD.err && { echo '-- stderr --'; head -6 /tmp/p11_stepD.err; }
show out/p11_stepD_fixed.json D

echo "########## 步骤 F：D 对基线 A 只读比对（四类全空 = 未变）##########"
D=$(batch_of out/p11_stepD_fixed.json)
"$PY" "$REPO/scratch/tools/p11_readonly_compare.py" "$A" "$D"

echo "########## 基线历史 ##########"
"$PY" "$REPO/scratch/tools/p11_baselines.py"
