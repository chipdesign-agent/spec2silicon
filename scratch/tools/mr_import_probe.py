import sys
sys.path.insert(0, "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
import scratch.tools.mr_four_sample as d  # noqa
import tests.integration.test_patch_lineage_mysql as tpl
import tests.integration.test_debug_execution_mysql as tdm
from app.persistence.space_store import SpaceAdminStore

for name in ("Harness", "IMAGE", "_scope", "RevisionLedgerService",
             "RevisionLedgerStore", "UnifiedArtifactBytes"):
    assert hasattr(tpl, name), "tpl missing " + name
for name in ("EDITS", "EXAMPLE", "assets", "AgentRepairPolicy", "POLICY"):
    assert hasattr(tdm, name), "tdm missing " + name
assert hasattr(SpaceAdminStore, "resolve_workspace")
import inspect
print("Harness.register:", inspect.signature(tpl.Harness.register))
print("Harness.submit:", inspect.signature(tpl.Harness.submit))
print("IMPORTS_OK", list(tdm.EDITS))
