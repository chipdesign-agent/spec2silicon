"""隔离统一实例的端到端验收：登录 → 设计 → 草稿 → Revision → 受管仿真 → 原生 XML。

凭据从隔离实例启动日志里的一次性打印读取（scratchdev / 随机密码），不碰用户
真实凭据文件；证据 JSON 只写 checksum 与计数，不写任何明文密码。

红线：PASS 只认 results.xml 的真实计数（7/0/0），退出码不算数。
"""
from __future__ import annotations

import json
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TERMINAL_STATES = {"PASSED", "FAILED", "BLOCKED", "CANCELED", "TIMEOUT", "OOM", "INTERRUPTED"}
PASSWORD_LINE = re.compile(r"^\s+password: (\S+)\s*$")
USERNAME_LINE = re.compile(r"^\s+username: (\S+)\s*$")


def _latest_state() -> tuple[dict, Path]:
    candidates = sorted(
        (ROOT / "scratch").glob("unified-live-*/instance.json"),
        key=lambda path: path.stat().st_mtime,
    )
    if not candidates:
        raise SystemExit("没有找到 instance.json：隔离实例未启动")
    path = candidates[-1]
    return json.loads(path.read_text(encoding="utf-8")), path.parent


def _credentials() -> tuple[str, str]:
    lines = (ROOT / "scratch" / "unified-live.log").read_text(encoding="utf-8").splitlines()
    username = password = None
    for line in lines:
        match_user = USERNAME_LINE.match(line)
        match_pass = PASSWORD_LINE.match(line)
        if match_user:
            username = match_user.group(1)
        if match_pass:
            password = match_pass.group(1)
    if not username or not password:
        raise SystemExit("启动日志里没有一次性凭据打印")
    return username, password


def _draft_body(design_id: str, source: str) -> dict:
    return {
        "schema": 3,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": source}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    }


def main() -> int:
    from app.tools.eda.results_xml import assess_results_bytes

    state, state_dir = _latest_state()
    api = state["api"].rstrip("/")
    base = f"{api}/api/v3/workspaces/{'/'.join(state['scope'])}"
    username, password = _credentials()
    source = (ROOT / "examples" / "fifo" / "rtl" / "fifo.sv").read_text(encoding="utf-8")
    # 每次运行一个短令牌：design_key 与 Idempotency-Key 都带上它，
    # 这样在同一隔离实例上重跑不会撞 409（design_key 已存在）或幂等命中旧 Run。
    token = uuid.uuid4().hex[:12]
    evidence: dict = {"instance_suffix": state["suffix"], "schema": state["schema"],
                      "bucket": state["bucket"], "token": token}

    with httpx.Client(base_url=api, timeout=120.0, follow_redirects=False) as client:
        login = client.post("/api/v3/auth/local/login", json={"username": username, "password": password})
        assert login.status_code == 200, (login.status_code, login.text[:200])
        csrf = client.cookies.get("cda_csrf")
        assert csrf, "登录成功但没有 csrf Cookie"
        write_headers = {"X-CSRF-Token": csrf}

        session = client.get("/api/v3/auth/session")
        assert session.status_code == 200, (session.status_code, session.text[:200])
        evidence["session"] = {"subject": session.json()["subject"], "via": session.json()["via"]}

        profiles = client.get(f"{base}/workflow-profiles").json()
        managed = [p for p in profiles["items"] if p["workflow_id"] == "managed-simulation"]
        assert managed, profiles
        evidence["workflow"] = {"id": managed[0]["workflow_id"], "version": managed[0]["version"]}

        # design_key 只是登记名，带令牌保证唯一；top_module 仍是 RTL 里真实的 fifo。
        design_key = f"fifo-e2e-{token}"
        created = client.post(
            f"{base}/designs",
            json={"design_key": design_key, "display_name": "isolated e2e fifo", "top_module": "fifo"},
            headers=write_headers,
        )
        assert created.status_code == 201, (created.status_code, created.text[:300])
        design_id = created.json()["design_id"]
        design_url = f"{base}/designs/{design_id}"
        evidence["design_key"] = design_key
        evidence["design_id"] = design_id

        saved = client.put(
            f"{design_url}/draft", json=_draft_body(design_id, source),
            headers={**write_headers, "If-Match": "0"},
        )
        assert saved.status_code == 200, (saved.status_code, saved.text[:300])

        revision = client.post(
            f"{design_url}/revisions",
            json={"expected_draft_version": saved.json()["version"], "message": "isolated e2e"},
            headers=write_headers,
        )
        assert revision.status_code == 201, (revision.status_code, revision.text[:300])

        submitted = client.post(
            f"{design_url}/runs",
            json={
                "design_revision_id": revision.json()["design_revision_id"],
                "profile": "managed-simulation",
                "profile_version": managed[0]["version"],
                "top_module": "fifo",
                "resources": profiles["default_resources"],
                "accept_clamp": False,
            },
            headers={**write_headers, "Idempotency-Key": f"e2e-{state['suffix']}-{token}"},
        )
        assert submitted.status_code == 202, (submitted.status_code, submitted.text[:300])
        run_id = submitted.json()["run"]["run_id"]
        evidence["run_id"] = run_id

        deadline = time.monotonic() + 900
        detail = None
        while time.monotonic() < deadline:
            detail = client.get(f"{base}/runs/{run_id}").json()
            if detail["run"]["state"] in TERMINAL_STATES:
                break
            time.sleep(2.0)
        assert detail is not None and detail["run"]["state"] in TERMINAL_STATES, "Run 未进入终态"
        run = detail["run"]
        evidence["run_state"] = run["state"]
        assert run["state"] == "PASSED", run
        ref = run["manifest"]
        assert ref is not None, run

        manifest_url = f"{base}/runs/{run_id}/manifests/{ref['version']}"
        raw_manifest = client.get(manifest_url)
        assert raw_manifest.status_code == 200, raw_manifest.status_code
        from app.storage.artifact_store import sha256_of

        assert sha256_of(raw_manifest.content) == ref["checksum"] == raw_manifest.headers["X-Artifact-Checksum"]
        manifest = raw_manifest.json()
        publication = manifest["stages"][0]["publication"]
        native = publication["simulation"]
        assert native is not None, manifest["stages"][0]
        raw_result = client.get(f"{manifest_url}/stages/simulation/artifacts/results")
        assert raw_result.status_code == 200, raw_result.status_code
        assert sha256_of(raw_result.content) == native["result"]["checksum"]
        assert raw_result.headers["X-Artifact-Checksum"] == native["result"]["checksum"]
        assessed = assess_results_bytes(raw_result.content, expected_tests=7)
        counts = (assessed.counts.tests, assessed.counts.failures, assessed.counts.skipped)
        assert counts == (7, 0, 0), counts
        evidence["results"] = {"tests": counts[0], "failures": counts[1], "skipped": counts[2],
                               "checksum": native["result"]["checksum"]}
        evidence["container_execution_id"] = publication["container_execution_id"]

        result_path = state_dir / "results.xml"
        result_path.write_bytes(raw_result.content)
        manifest_path = state_dir / "run-manifest.json"
        manifest_path.write_bytes(raw_manifest.content)
        evidence["evidence_files"] = [result_path.name, manifest_path.name]
        evidence["safety"] = {
            "live_database_written": False,
            "live_bucket_written": False,
            "user_credentials_used": False,
            "global_prune_used": False,
        }
        evidence["status"] = "PASS"

    report = state_dir / "e2e-verification.json"
    report.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    print(json.dumps({"status": "PASS", "report": str(report), "run_id": run_id,
                      "results": evidence["results"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback

        traceback.print_exc()
        raise SystemExit(1) from None
