#!/usr/bin/env bash
# 独立核对浏览器验收真实证据（不看子代理文字，只看栈日志/落盘）。
LOG=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/browser-stack.log
PARENT=f9c36224e548410ca5106e58663847c4
CHILD=937b445fa8044d1b89a073d95617e955
CHILD_REV=0b9ab6590fd541c69d811d6b42405c46

echo "=== approve (decide) POST/PATCH on parent ==="
grep -nE "(POST|PUT|PATCH) /api/v3/workspaces/local/default/dev/runs/$PARENT/patches" "$LOG" | head

echo "=== reverify POST on parent ==="
grep -nE "runs/$PARENT/patches/.*/reverify" "$LOG" | head

echo "=== child container: managed docker.create with child design_revision ==="
grep -nE "docker.*create.*design_revision=$CHILD_REV" "$LOG" | grep -o "cda.managed=1" | head -1
echo "child-revision create lines count: $(grep -cE "design_revision=$CHILD_REV" "$LOG")"

echo "=== job container for child (managed label present) ==="
grep -nE "design_revision=$CHILD_REV" "$LOG" | head -3

echo "=== any isolation:none / test-scaffold marker for child? (should be absent) ==="
grep -nE "isolation.?none|test scaffold|local_simulation" "$LOG" | head || echo "(none)"

echo "=== child results artifact fetched by browser (200) ==="
grep -nE "runs/$CHILD/manifests/[0-9]+/stages/simulation/artifacts/results" "$LOG" | tail -3

echo "DONE"
