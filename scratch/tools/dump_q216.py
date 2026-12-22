import json
import re

SRC = "/mnt/c/Users/aw/.qoder/cache/projects/chipdesign-agent-1fe66e26/conversation-history/feeb287c/feeb287c.jsonl"
DST = "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/query_216_full.md"

out = []
with open(SRC, encoding="utf-8") as handle:
    for line in handle:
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
        if m:
            out.append(m.group(1).strip())

q = out[216]
with open(DST, "w", encoding="utf-8") as w:
    w.write(f"# [216] 全文（{len(q)} 字符）——后半段\n\n{q[2400:]}\n")
print("written", DST, len(q))
