import json
import re

SRC = "/mnt/c/Users/aw/.qoder/cache/projects/chipdesign-agent-1fe66e26/conversation-history/feeb287c/feeb287c.jsonl"
DST = "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/queries_205_231.md"

out = []
with open(SRC, encoding="utf-8") as handle:
    for lineno, line in enumerate(handle, 1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("role") != "user":
            continue
        parts = rec.get("message", {}).get("content", [])
        text = "".join(
            p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text"
        )
        m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.S)
        if not m:
            continue
        d = re.search(r"The current system time is ([A-Za-z]+, \w+ \d+, \d{4})", text)
        out.append((lineno, d.group(1) if d else "-", m.group(1).strip()))

with open(DST, "w", encoding="utf-8") as w:
    for i in range(203, len(out)):
        ln, date, q = out[i]
        w.write(f"\n\n===== [{i}] line={ln} {date} len={len(q)} =====\n{q[:2600]}\n")
print("written", DST)
