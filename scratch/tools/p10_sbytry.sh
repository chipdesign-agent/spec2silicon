#!/usr/bin/env bash
# 容器内直接跑 sby 的试验台：只改临时副本，不动仓库资产。
# $1=设计名  $2=multiclock on|off  $3=depth
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
MC=${2:-off}
DEPTH=${3:-32}
docker run --rm --network=none -v "$REPO":/repo:ro cda-eda:formal bash -lc "
set -e
rm -rf /tmp/t && mkdir -p /tmp/t/rtl /tmp/t/formal
cp /repo/examples/$DES/rtl/$DES.sv /tmp/t/rtl/
cp /repo/examples/$DES/formal/${DES}_sva.sv /tmp/t/formal/
cp /repo/examples/$DES/formal/${DES}_bmc.sby /tmp/t/formal/
cd /tmp/t/formal
if [ '$MC' = off ]; then sed -i '/^multiclock/d' ${DES}_bmc.sby; fi
sed -i 's/^depth .*/depth $DEPTH/' ${DES}_bmc.sby
echo '--- effective sby ---'; cat ${DES}_bmc.sby
sby -f ${DES}_bmc.sby 2>&1 | tail -20
echo '--- status ---'; cat checked/status
"
