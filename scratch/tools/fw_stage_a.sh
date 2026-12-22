#!/usr/bin/env bash
# failure_window 契约分裂 Stage A：生产者、消费者、落点、既有记录。只读。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== 1. 落点常量与文件名 ====="
grep -rn "CDA_FAILURE_CONTEXT\|failure_context" app scripts tests examples --include=*.py --include=*.mk --include=Makefile 2>/dev/null | grep -v __pycache__ | head -30

echo
echo "===== 2. 生产者 A：CycleBench.check 写出的结构 ====="
grep -n "schema_version" -B6 -A6 app/verification/packages/drivers.py | head -40

echo
echo "===== 3. 生产者 B：FailureRecorder 落盘逻辑 ====="
sed -n '48,140p' app/tools/eda/failure_window.py

echo
echo "===== 4. 消费者：谁解析这份文件 ====="
grep -rn "FailureWindow\b" app tests --include=*.py | grep -v __pycache__ | head -20
echo "-- model_validate / parse 调用点:"
grep -rn "FailureWindow.model_validate\|FailureWindow(.*parse\|json.loads" app/tools/eda/failure_window.py | head

echo
echo "===== 5. 增强验证套件（谁用 CycleBench，谁用 FailureRecorder）====="
echo "-- CycleBench 引用:"
grep -rln "CycleBench" examples tests app 2>/dev/null | grep -v __pycache__ | head -10
echo "-- FailureRecorder 引用:"
grep -rln "FailureRecorder" examples tests app 2>/dev/null | grep -v __pycache__ | head -10

echo
echo "===== 6. PROGRESS.md 里的既有记录 ====="
grep -n "failure_window\|failure_context\|FailureWindow\|失败现场" PROGRESS.md | head -12
