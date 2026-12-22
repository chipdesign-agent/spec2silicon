import subprocess

raw = subprocess.run(
    ["git", "cat-file", "commit", "HEAD"],
    capture_output=True, check=True,
).stdout
head, _, body = raw.partition(b"\n\n")
print("commit_object_bytes", len(raw), "body_bytes", len(body))
print("has_CR", b"\r" in body)
try:
    text = body.decode("utf-8")
    print("utf8_decode OK")
except UnicodeDecodeError as exc:
    print("utf8_decode FAIL", exc)
    raise SystemExit(1)
lines = text.splitlines()
print("subject:", lines[0])
print("body_lines", len(lines))
for probe in ("多 suite 聚合与六项修补（TD-01）", "并发隔离（TD-04）", "历史证据状态只读补算（TD-02）", "MAX_SUITES 上限 9", "本次新增失败 0"):
    print(("FOUND  " if probe in text else "MISSING"), probe)
