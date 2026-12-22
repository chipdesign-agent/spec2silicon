"""Validate one saved HTTP CLI Cocotb report with the production parser."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools.eda.results_xml import assess_results_xml


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_http_cli_results.py RESULTS_XML EXPECTED_TESTS")
    path = Path(sys.argv[1]).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        raise SystemExit("results.xml path must remain inside the repository workspace")
    assessment = assess_results_xml(path, expected_tests=int(sys.argv[2]))
    print(json.dumps({
        "path": str(path.relative_to(ROOT)),
        "bytes": path.stat().st_size,
        "tests": assessment.counts.tests,
        "failures": assessment.counts.failures,
        "skipped": assessment.counts.skipped,
        "verdict": assessment.verdict.value,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
