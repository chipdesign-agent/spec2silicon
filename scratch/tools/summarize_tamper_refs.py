import json
from collections import Counter
from pathlib import Path

path = Path("scratch/v2-retirement-phase0-live-artifact-diagnosis.json")
payload = json.loads(path.read_text(encoding="utf-8"))
print("mismatch_count", payload["mismatch_count"])
print("referenced_mismatch_count", payload["referenced_mismatch_count"])
tables = Counter()
samples = []
for item in payload["errors"]:
    if item.get("issue") != "object_mismatch":
        continue
    for ref in item.get("references") or []:
        tables[(ref.get("table"), ref.get("field"))] += 1
        if len(samples) < 6:
            samples.append({"key": item["key"], "table": ref.get("table"), "row": ref.get("row")})
print("referencing rows by table/field:")
for key, count in tables.items():
    print(" ", key, count)
print("samples:")
print(json.dumps(samples, ensure_ascii=False, indent=2))
