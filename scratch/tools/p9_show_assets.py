"""打印 oss-cad-suite-build 最新 release 的全部资产名（Phase 9 探测辅助，只读本地 JSON）。"""
import json
import pathlib

d = json.loads(pathlib.Path("/home/aw/cda-oss-release.json").read_text())
print("tag:", d.get("tag_name"), "published:", d.get("published_at"))
for a in d.get("assets", []):
    print(f"  {a['name']}  {a['size']}  {a['browser_download_url']}")
