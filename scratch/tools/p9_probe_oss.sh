#!/usr/bin/env bash
# Phase 9 探测第 3 段：OSS CAD Suite 可得性、磁盘余量。只读，不下载。
LOG=/home/aw/cda-probe-oss.log
: > "$LOG"

echo "== disk free ==" >> "$LOG"
df -h /home /mnt/c | cat >> "$LOG" 2>&1

echo "== github api: oss-cad-suite-build latest ==" >> "$LOG"
curl -sS -m 60 https://api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/latest \
  -o /home/aw/cda-oss-release.json -w 'http=%{http_code} size=%{size_download}\n' >> "$LOG" 2>&1
python3 - <<'PY' >> "$LOG" 2>&1
import json, pathlib
p = pathlib.Path("/home/aw/cda-oss-release.json")
if p.exists() and p.stat().st_size:
    try:
        d = json.loads(p.read_text())
        print("release_tag:", d.get("tag_name"))
        hits = [a for a in d.get("assets", []) if "linux-x64" in a.get("name", "") and a.get("name", "").endswith(".tar.gz")]
        for a in hits:
            print(" asset:", a.get("name"), a.get("size"), a.get("browser_download_url"))
        if not hits:
            print(" no linux-x64 tar.gz asset; total assets:", len(d.get("assets", [])))
    except Exception as exc:
        print("parse_error", type(exc).__name__, exc)
else:
    print("no_metadata")
PY

echo "== pypi / release host reachability ==" >> "$LOG"
curl -sS -m 60 -o /dev/null -w 'yowasp_simple=%{http_code}\n' https://pypi.org/simple/yowasp-yosys/ >> "$LOG" 2>&1
curl -sS -m 30 -o /dev/null -w 'github_releases=%{http_code}\n' \
  -I https://github.com/YosysHQ/oss-cad-suite-build/releases >> "$LOG" 2>&1

echo "PROBE_OSS_DONE"
