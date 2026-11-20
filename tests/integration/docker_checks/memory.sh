#!/bin/sh
# C-5b 资源限制：--memory 生效时必须 OOM（MemoryError 或被 cgroup 杀掉，exit 137）。
python - <<'PY'
chunks = []
try:
    for index in range(8):
        chunks.append(bytearray(512 * 1024 * 1024))
        print(f"ALLOC {(index + 1) * 512}MB", flush=True)
except MemoryError as exc:
    print(f"MEMORY_ERROR {len(chunks) * 512}MB {exc}", flush=True)
else:
    print(f"MEMORY_LIMIT_NOT_HIT {len(chunks) * 512}MB", flush=True)
PY
echo "PY_EXIT=$?"
