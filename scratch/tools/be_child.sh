#!/usr/bin/env bash
LOG=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/browser-stack.log
CHILDJOB=595fd5671b4d542c9997de3ef46b7870
echo "=== child job lifecycle (create/start/logs/rm) ==="
grep -nE "cda.job=$CHILDJOB|docker.*$CHILDJOB" "$LOG" | head
echo "=== child results.xml streamed + finalize outcome ==="
grep -nE "job=$CHILDJOB|595fd5671b4d" "$LOG" | grep -iE "logs|rm|exit|outcome|pass|fail|final" | head
echo "=== worker run_once / finalize PASSED mentions after child create (line>281) ==="
awk 'NR>281 && NR<360 && (/PASSED/ || /final/ || /simulation/ && /outcome/)' "$LOG" | grep -iE "pass|final|outcome|results" | head -20
echo "=== container rm for child (execution completed) ==="
grep -nE "docker.*rm.*cda-595fd5671b4d|9298|docker.*rm.* 9" "$LOG" | tail -5
echo "DONE"
