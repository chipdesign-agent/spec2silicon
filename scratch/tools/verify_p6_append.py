"""确认 PROGRESS.md 的改动只是追加，未触碰既有正文。"""

from pathlib import Path

root = Path(__file__).resolve().parents[2]
now = (root / "PROGRESS.md").read_bytes()
before = (root / "scratch" / "PROGRESS.md.bak-p6").read_bytes()
print("prefix_untouched:", now.startswith(before), "| appended_bytes:", len(now) - len(before))
