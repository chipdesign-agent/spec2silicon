"""Print the last N transcript entries (role + text excerpt) for context recovery."""
from __future__ import annotations

import json
import sys

PATH = (
    "/mnt/c/Users/aw/.qoder/cache/projects/chipdesign-agent-1fe66e26/"
    "conversation-history/47f9be7a/47f9be7a.jsonl"
)


def text_of(entry: dict) -> str:
    content = entry.get("message", {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(item.get("text", ""))
                elif item.get("type") == "tool_use":
                    parts.append(f"<tool_use {item.get('name')}>")
                elif item.get("type") == "tool_result":
                    parts.append("<tool_result>")
            else:
                parts.append(str(item))
        return " ".join(parts)
    return str(content)


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    width = int(sys.argv[2]) if len(sys.argv) > 2 else 900
    with open(PATH, encoding="utf-8") as handle:
        lines = [line for line in handle.read().splitlines() if line.strip()]
    print(f"total_lines={len(lines)}")
    for line in lines[-count:]:
        entry = json.loads(line)
        body = text_of(entry)
        print(f"--- role={entry.get('role')} ts={entry.get('timestamp')}")
        print(body[:width].replace("\n", " \n"))


if __name__ == "__main__":
    main()
