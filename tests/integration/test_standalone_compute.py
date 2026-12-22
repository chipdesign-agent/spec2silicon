"""Opt in on Linux with a locally available, digest-pinned EDA Docker image."""
import os
import secrets
import time

import pytest


@pytest.mark.skipif(not os.getenv("CDA_TEST_RUNNER_IMAGE"), reason="requires a pinned Linux EDA image")
def test_standalone_fifo(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.v3.standalone_runner import create_app
    from app.models.enums import Verdict
    from app.models.rtl_bundle import BundleTextInput, SourceText, text_bundle_digest
    from app.runtime.workspace import repository_root
    from app.scheduling.unified_publication import remote_simulation_input_digest
    from app.storage.artifact_store import sha256_of
    from app.tools.eda.remote_adapter import SubmitRequest
    from app.tools.eda.results_xml import assess_results_bytes
    from app.verification.registry import managed_visible_suite

    token = secrets.token_urlsafe(48)
    monkeypatch.setenv("CDA_HTTP_CLI_RUNNER_TOKEN", token)
    monkeypatch.setenv("CDA_HTTP_CLI_RUNNER_ALLOWED_CIDRS", "127.0.0.1/32")
    monkeypatch.setenv("EDA_DOCKER_IMAGE", os.environ["CDA_TEST_RUNNER_IMAGE"])
    monkeypatch.setattr("app.api.v3.standalone_runner.scratch_root", lambda: tmp_path)
    monkeypatch.delenv("CDA_WORK_DIR", raising=False)
    root = repository_root()
    path = "rtl/fifo.sv"
    source = (root / "examples/fifo" / path).read_text(encoding="utf-8")
    bundle = BundleTextInput(top="fifo", entry_file=path, include_dirs=(".",),
                             parameters={"DATA_WIDTH": 8, "DEPTH": 16},
                             files=(SourceText(path=path, role="source", text=source),))
    make, suite = managed_visible_suite("fifo", root=root)
    checksum = sha256_of((root / suite.path).read_bytes())
    digest = text_bundle_digest({suite.path: checksum})
    attempt = secrets.token_hex(16)
    request = SubmitRequest(
        design="fifo", top="fifo", entry_file=path, files=((path, source),),
        verification_entry_file=suite.path, verification_assets=(
            (make, "support", sha256_of((root / make).read_bytes())), (suite.path, "testbench", checksum)),
        verification_digest=digest, bundle_digest=text_bundle_digest(bundle.model_dump(mode="json")),
        input_digest=remote_simulation_input_digest(bundle, verification_digest=digest,
                                                     expected_tests=suite.expected_tests),
        attempt_identity=sha256_of(attempt.encode()), fencing_token=1, idempotency_key=attempt,
        expected_tests=suite.expected_tests, timeout_s=300,
    )
    url = "/api/v3/internal/eda/http-cli-bridge"
    with TestClient(create_app(), client=("127.0.0.1", 12345)) as client:
        assert client.post(url, json={}).status_code == 401

        def call(op, payload):
            response = client.post(url, json=payload, headers={
                "X-CDA-Operation": op, "Authorization": "Bearer " + token})
            assert response.status_code == 200, response.text
            return response.json()

        discovery = call("discover", {})
        assert discovery["tools"], discovery
        data = request.model_dump(mode="json")
        accepted = call("submit", data)
        job = {"remote_job_id": accepted["remote_job_id"]}
        assert call("submit", data)["remote_job_id"] == job["remote_job_id"]
        for _ in range(350):
            state = call("query", job)
            if state["state"] not in {"queued", "running"}:
                break
            time.sleep(1)
        assert state["state"] == "succeeded", state.get("detail")
        files = call("collect", job)
        assert files["input_digest"] == request.input_digest
        report, = files["files"]
        assert report["name"] == "results.xml"
        xml = report["content"].encode()
        assert sha256_of(xml) == report["checksum"] == state["native_report_checksum"]
        result = assess_results_bytes(xml, expected_tests=suite.expected_tests)
        assert result.verdict == Verdict.PASS
        print("Verified FIFO results.xml:", result.counts, report["checksum"])
