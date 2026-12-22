import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.errors import InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactKind, ArtifactRef
from app.tools.eda.orfs import OrfsPPA
from app.tools.eda.orfs_exploration import OrfsExploreRequest, OrfsObservation, explore_orfs, pareto_front


def _sample(pinned=True):
    raw = (Path(__file__).parents[1] / "fixtures/orfs/orfs_6_report.json").read_bytes()
    supplied = {}
    settings = {"top": "fifo", "platform": "sky130hd", "clock_port": "clk", "clock_period_ns": 10.0}
    for key, util in (("a", 40), ("b", 45)):
        runner_id = f"orfs-{key}"
        refs = {
            name: ArtifactRef(
                run_id=runner_id, name=f"item-{i}", filename=name, version=1,
                checksum="sha256:" + str(i) * 64,
                size_bytes=1, media_type="application/octet-stream", kind=ArtifactKind.REPORT,
            )
            for i, name in enumerate(("6_report.json", "6_final.gds", "constraint.sdc", "request"))
        }
        params = {**settings, "core_utilization": util, "rtl_ref": refs["6_final.gds"].model_dump()}
        supplied[key * 32] = SimpleNamespace(
            run_id=key * 32, runner_run_id=runner_id, design_id="design", revision_id="r1",
            report=SimpleNamespace(
                run_id=runner_id, design="fifo", platform="sky130hd", status="OK", isolation="docker",
                artifacts=refs, timing_scope="single_corner_orfs_finish", drc_scope="detailed_router_only",
                route_drc_violations=0,
            ),
            status="succeeded", top_module="fifo", platform="sky130hd", params=params,
            started_at=None, finished_at=None,
        )

    def read(ref):
        if ref.filename == "6_report.json":
            return raw
        if ref.filename == "constraint.sdc":
            return b"create_clock"
        key = ref.run_id[-1]
        return json.dumps({
            **settings, "core_utilization": supplied[key * 32].params["core_utilization"],
            "sandbox_image": "orfs@" + "sha256:" + "e" * 64 if pinned else "orfs:latest",
        }).encode()

    return supplied, read


@pytest.mark.parametrize("pinned", [True, False])
def test_orfs_preview_filters_prior_trials_and_preserves_pinning_state(pinned):
    supplied, read = _sample(pinned=pinned)
    client = Mock()
    client.generate.return_value = '{"core_utilizations":[40, 50, 50]}'
    request = OrfsExploreRequest(baseline_run_id="a" * 32, history_run_ids=("b" * 32,))
    result = explore_orfs(request, design_id="design", load=supplied.get, read=read, client=client)
    assert result.comparison_certified is pinned
    assert not result.signoff
    assert result.ai_trials == (50,)
    assert result.fixed_trials == (35, 30, 50)
    assert len(result.observations) == 2
    assert not set(result.fixed_trials) & {40, 45}
    assert '"available_core_utilizations"' in client.generate.call_args.kwargs["prompt"]


def test_orfs_preview_rejects_other_design_or_revision_before_inference():
    supplied, read = _sample()
    client = Mock()
    request = OrfsExploreRequest(baseline_run_id="a" * 32, history_run_ids=("b" * 32,))
    with pytest.raises(ResourceNotFoundError):
        explore_orfs(request, design_id="other", load=supplied.get, read=read, client=client)
    supplied["b" * 32].revision_id = "r2"
    with pytest.raises(InvalidRequestError, match="RTL"):
        explore_orfs(request, design_id="design", load=supplied.get, read=read, client=client)
    client.generate.assert_not_called()


def test_pareto_never_prefers_a_timing_failure_or_missing_drc():
    def row(key, area, watts, slack, drc):
        return OrfsObservation(
            run_id=key, core_utilization=40, report_checksum="sha256:" + "a" * 64,
            ppa=OrfsPPA(
                instance_area_um2=area, power_total_w=watts,
                setup_ws_ns=slack, hold_ws_ns=0.05,
            ),
            route_drc_violations=drc, toolchain_pinned=True,
        )
    assert pareto_front((
        row("a", 10, 0.2, 1, 0), row("tradeoff", 12, 0.1, 2, 0),
        row("dominated", 12, 0.3, 0.1, 0), row("timing-fail", 2, 0.01, -1, 0),
        row("drc-unknown", 1, 0.01, 2, None),
    )) == ("a", "tradeoff")
