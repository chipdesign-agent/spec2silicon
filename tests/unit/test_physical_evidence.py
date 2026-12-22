from pathlib import Path

import pytest

from app.errors import InvalidRequestError, ResourceNotFoundError, SecretLeakError
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.physical_evidence import PhysicalEvidenceStore
from app.tools.eda.physical_risk import collect_physical_risk, review_physical
from app.agent.llm import ScriptedLLM


def store(root: Path, run: str = "run1", workspace: str = "dev") -> PhysicalEvidenceStore:
    scope = ResourceScope.workspace_scope("acme", "chip", workspace, "user:owner")
    return PhysicalEvidenceStore(ArtifactStore(root), scope, "design1", run)


def test_reports_are_immutable_scoped_and_checksummed(tmp_path: Path) -> None:
    evidence = store(tmp_path)
    first = evidence.add(category="thermal", source="tool_estimate", filename="热报告.rpt",
                         conditions="SS, 85 C", uploaded_by="alice", data=b"junction 91 C")
    second = evidence.add(category="thermal", source="silicon_measurement", filename="热报告.rpt",
                          conditions="lab", uploaded_by="alice", data=b"junction 92 C")
    assert first.id != second.id and first.checksum != second.checksum
    assert {item.id for item in evidence.list()} == {first.id, second.id}
    assert evidence.artifacts.read_bytes(evidence.get(first.id).artifact) == b"junction 91 C"
    assert store(tmp_path, run="run2").list() == []
    with pytest.raises(ResourceNotFoundError):
        store(tmp_path, workspace="other").get(first.id)
    assert evidence.review_context()[0]["excerpt"]


@pytest.mark.parametrize("filename,data", [("../bad.txt", b"x"), ("bad.pdf", b"fake"),
    ("bad.html", b"x"), ("bad.csv", b"\xff"), ("empty.txt", b"")])
def test_invalid_attachments_are_rejected(tmp_path: Path, filename: str, data: bytes) -> None:
    with pytest.raises(InvalidRequestError):
        store(tmp_path).add(category="ir_em", source="tool_estimate", filename=filename,
                            conditions="", uploaded_by="alice", data=data)


def test_binary_is_not_interpreted_and_external_evidence_is_guarded(tmp_path: Path) -> None:
    evidence = store(tmp_path)
    evidence.add(category="yield", source="foundry_report", filename="report.pdf", conditions="",
                 uploaded_by="alice", data=b"%PDF-1.7 test")
    context = evidence.review_context()
    assert "excerpt" not in context[0]
    risk = collect_physical_risk(run_id="run1", revision_id="rev1", status="pending", report=None)
    with pytest.raises(SecretLeakError):
        review_physical(risk, "Review", env={}, llm=ScriptedLLM([]),
                        external_reports=[{"id": "external:1", "excerpt": "password=example123456"}])
