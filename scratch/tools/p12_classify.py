"""把 Phase 1.2 各批次的 junit XML 聚合成失败/INFRA 口径。"""
import collections
import glob
import re
import sys
import xml.etree.ElementTree as ET

patterns = sys.argv[1:] or ["scratch/p12-p*-*.xml"]
rows = collections.Counter()
files = collections.defaultdict(set)
for pattern in patterns:
    for path in sorted(glob.glob(pattern)):
        tree = ET.parse(path)
        for case in tree.iter("testcase"):
            for child in case:
                tag = child.tag.lower()
                if tag not in ("error", "failure"):
                    continue
                raw = (child.get("message") or "") + " " + (child.text or "")[:200]
                if "INFRA_FAULT" in raw or "未就绪" in raw or "not ready" in raw:
                    kind = "INFRA"
                else:
                    kind = tag.upper()
                key = (kind, re.sub(r"[0-9a-f]{8,}", "<hex>", raw[:90]).replace("\n", " "))
                rows[key] += 1
                files[key].add(case.get("classname") or case.get("name", "?"))

total = 0
for (kind, msg), count in sorted(rows.items(), key=lambda item: -item[1]):
    total += count
    print(f"{count:>3}  {kind:<8} {msg}")
    for cls in sorted(files[(kind, msg)])[:6]:
        print(f"          · {cls}")
print(f"--- 合计异常条数 {total} ---")
