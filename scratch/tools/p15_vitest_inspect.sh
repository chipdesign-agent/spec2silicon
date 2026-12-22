#!/usr/bin/env bash
# 看 5 个红测的具体报错，判定是我改导航引起的还是既有失败。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools || exit 2

echo "== 每个 FAIL 之后的第一处断言/异常（±6 行）=="
grep -aA 8 '^ FAIL ' p15-vitest.log | grep -aE 'FAIL |AssertionError|Error:|expected|→|✗|Unable to|Found multiple' | cut -c1-190 | head -40

echo
echo "== 是否提到 DesignShell / design.gone / forgetDesign / navigation =="
grep -acE 'DesignShell|design\.gone|forgetDesign|Design sections' p15-vitest.log
grep -aE 'DesignShell|design\.gone|forgetDesign|Design sections' p15-vitest.log | cut -c1-190 | head -12

echo
echo "== 失败文件清单 =="
grep -a '^ FAIL ' p15-vitest.log | sort -u
