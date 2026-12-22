#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== T1. 命中的错误语义计数 ==='
grep -o 'LLM_UNAVAILABLE\|SECRET_LEAK_DETECTED\|InputViewError\|PROMPT_INJECTION_DETECTED\|DESIGN_GENERATION_FAILED\|PromptInjection' out/BENCH_DEBUG_REPLAY.json | sort | uniq -c

echo
echo '=== T2. 首个样本的完整记录 ==='
/home/aw/.venvs/cda/bin/python - <<'PY'
import json
d = json.load(open("out/BENCH_DEBUG_REPLAY.json", encoding="utf-8"))
print("顶层类型", type(d).__name__, "键", list(d)[:10] if isinstance(d, dict) else len(d))
rows = d.get("samples") or d.get("results") or d.get("runs") or []
if isinstance(rows, dict):
    rows = list(rows.values())
print("样本数", len(rows))
for row in rows[:2]:
    print(json.dumps(row, ensure_ascii=False, indent=2)[:1600])
    print("-" * 60)
PY

echo
echo '=== T3. 是否有 status 字段分布 ==='
grep -o '"status": "[A-Z_]*"' out/BENCH_DEBUG_REPLAY.json | sort | uniq -c
