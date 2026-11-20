#!/bin/sh
# D 加固验证：源码目录必须只读，独立输出目录必须可写。
REPO="$1"
python - "$REPO" <<'PY'
import os
import sys

repo = sys.argv[1]
example = os.path.join(repo, "examples", "fifo")


def open_append(path: str) -> None:
    handle = open(path, "a")
    handle.close()


for name in ("rtl/fifo.sv", "verification/fifo_test.py", "Makefile", "spec.yaml"):
    path = os.path.join(example, name)
    try:
        open_append(path)
        print(f"SOURCE_APPEND_OK {name}")
    except OSError as exc:
        print(f"SOURCE_APPEND_DENIED {name} {type(exc).__name__}: {exc}")

created = os.path.join(example, "rtl", "p65_new_file.sv")
try:
    with open(created, "w", encoding="utf-8") as handle:
        handle.write("// p65 escape probe\n")
except OSError as exc:
    print(f"SOURCE_CREATE_DENIED {type(exc).__name__}: {exc}")
else:
    print("SOURCE_CREATE_OK")
    os.unlink(created)

marker = os.path.join(example, "out", "p65_hardened_write.txt")
os.makedirs(os.path.dirname(marker), exist_ok=True)
try:
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("container output dir write\n")
except OSError as exc:
    print(f"OUTPUT_WRITE_DENIED {type(exc).__name__}: {exc}")
else:
    print("OUTPUT_WRITE_OK")
    os.unlink(marker)
PY
echo "PY_EXIT=$?"
