import json
import re

SRC = "/mnt/c/Users/aw/.qoder/cache/projects/chipdesign-agent-1fe66e26/conversation-history/feeb287c/feeb287c.jsonl"
DST = "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/user_queries_report.md"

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
        out.append((lineno, d.group(1) if d else "-", " ".join(m.group(1).split())))

with open(DST, "w", encoding="utf-8") as w:
    w.write(f"# 用户请求时间线（共 {len(out)} 条）\n\n")
    slim = [i for i, r in enumerate(out) if re.search(r"精简|臃肿|瘦身|冗余|代码量|重复代码", r[2])]
    w.write("## A. 含“精简/臃肿/瘦身/冗余/代码量”的请求\n\n")
    for i in slim:
        ln, date, q = out[i]
        w.write(f"- **[{i}]** line={ln} · {date}\n  > {q[:900]}\n\n")
    ws = [i for i, r in enumerate(out) if re.search(r"workspace|Workspace|画布|canvas|Canvas|工作区|项目空间", r[2])]
    w.write("\n## B. 含 workspace / 画布 / 工作区 的请求\n\n")
    for i in ws:
        ln, date, q = out[i]
        flag = "  ⬅ *在精简请求之前*" if slim and i < slim[0] else ""
        w.write(f"- **[{i}]** line={ln} · {date}{flag}\n  > {q[:900]}\n\n")
    w.write("\n## C. 全量顺序（索引 | 日期 | 摘要 120 字）\n\n```\n")
    for i, (ln, date, q) in enumerate(out):
        w.write(f"[{i:3d}] {date:22s} {q[:120]}\n")
    w.write("```\n")
print("written", DST)
