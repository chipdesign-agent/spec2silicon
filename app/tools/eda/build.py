"""确定性构建身份；只在显式运行时获取实际执行环境的工具版本。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.errors import ToolNotInstalledError, UnsupportedToolError
from app.models.rtl_bundle import RTLBundle
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import BuildKey, file_digest
from app.tools.eda.profiles import DEFAULT_PROFILE_ID, SimulatorProfile

RECIPE = Path(__file__).with_name("simulation.mk")

#: cxx 探测顺序：通用名优先，其次是 conda-forge 工具链的 triplet 名。
#: cda-eda 镜像只有后者（BLOCKER-006），宿主通常两者都有。
CXX_PROBES = ("cxx.version", "cxx.triplet.version")


def _tool_version(executor: ProcessExecutor, keys: tuple[str, ...]) -> str:
    missing: ToolNotInstalledError | None = None
    executed = False
    for key in keys:
        try:
            result = executor.run(key, timeout_s=30)
        except ToolNotInstalledError as exc:
            missing = exc
            continue
        executed = True
        if result.exit_code == 0 and not result.timed_out and result.combined_output.strip():
            return result.combined_output.strip()
    if not executed and missing is not None:
        raise missing
    raise UnsupportedToolError("无法取得构建工具版本", tool=keys[0].split(".")[0])


def build_key(
    executor: ProcessExecutor,
    *,
    rtl: Path,
    testbench: Path,
    trace: str = "none",
    coverage: bool = False,
    extra_sources: tuple[Path, ...] = (),
    bundle: RTLBundle | None = None,
    verification_files: tuple[Path, ...] = (),
    execution_configuration: dict[str, object] | None = None,
    profile: SimulatorProfile | None = None,
) -> BuildKey:
    versions = [
        (name, _tool_version(executor, (f"{name}.version",)))
        for name in ("verilator", "cocotb", "make")
    ]
    versions.append(("cxx", _tool_version(executor, CXX_PROBES)))
    source_digest = file_digest(rtl, testbench, *extra_sources)
    custom_profile = profile is not None and profile.profile_id != DEFAULT_PROFILE_ID
    if (
        bundle is not None
        or verification_files
        or execution_configuration is not None
        or custom_profile
    ):
        payload: dict[str, object] = {
            "schema_version": 3,
            "sources": source_digest,
            "bundle": bundle.identity() if bundle is not None else None,
            "verification_files": [
                {
                    "path": path.resolve().relative_to(RECIPE.parents[3]).as_posix(),
                    "checksum": file_digest(path),
                }
                for path in verification_files
            ],
            "execution_configuration": execution_configuration,
        }
        if profile is not None:
            payload["simulator_profile"] = profile.identity()
        source_digest = hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
    return BuildKey(
        trace=trace,
        coverage=coverage,
        isolation="docker" if executor.sandboxed else "none",
        tool_versions=tuple(versions),
        source_digest=source_digest,
        recipe_digest=file_digest(RECIPE),
        image=executor.sandbox_image,
    )
