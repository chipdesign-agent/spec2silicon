#!/usr/bin/env bash
set -eu
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
python3 - <<'PY'
import re

src = open("web/src/i18n/I18nContext.tsx", encoding="utf-8").read()
test = open("web/src/components/orfs/PhysicalDesignView.test.tsx", encoding="utf-8").read()

m = re.search(r'"phys\.stage\.count": \[\s*"([^"]+)"', src)
print("template :", repr(m.group(1)))
for line in test.splitlines():
    if "archived entries" in line:
        print("assert   :", repr(line.strip()))

# 逐字符比对模板渲染后的期望串
expected = m.group(1).replace("{count}", "4").replace("{layout}", "2")
target = None
for line in test.splitlines():
    if 'getByText("4 archived' in line:
        target = re.search(r'getByText\("([^"]+)"\)', line).group(1)
print("expected :", repr(expected))
print("target   :", repr(target))
if target != expected:
    for i, (a, b) in enumerate(zip(expected, target)):
        if a != b:
            print(f"first diff at {i}: {a!r}(U+{ord(a):04X}) vs {b!r}(U+{ord(b):04X})")
            break
    print("len:", len(expected), len(target))
else:
    print("identical -> getByText failure must come from elsewhere")
PY
