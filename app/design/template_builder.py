"""Pin reviewed template inputs and materialize editable sources separately from verification assets."""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import Field

from app.design.models import (
    APPROVED_TEMPLATES, DesignModel, ReviewedTemplate, TemplateConfig, TemplateSelection,
)
from app.design.source_draft import SourceAsset, SourceDraft, SourceFile
from app.design.starter_ip import STARTERS
from app.design.template_checks import LINT_COMMAND, LINT_INPUTS, LINT_OUTPUT
from app.errors import InvalidRequestError, PreconditionFailedError
from app.models.design_snapshot import DeclaredPort, DesignConfiguration, SynthesisConfig, text_digest
from app.models.enums import ArtifactKind
from app.models.workflow_contracts import read_repository_file, stable_digest
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.verification.packages.catalog import DEFAULT_PARAMETERS, PARAMETER_VALUES
from app.verification.registry import get_design_profile, load_registered_spec


class BuilderOption(DesignModel):
    template: str
    title: str
    summary: str
    registered: bool
    defaults: dict[str, int] = Field(default_factory=dict)
    choices: dict[str, tuple[int, ...]] = Field(default_factory=dict)


def builder_options() -> list[BuilderOption]:
    from app.verification.registry import design_display_metadata

    result = []
    for name in APPROVED_TEMPLATES:
        labels = design_display_metadata(name)
        choices = dict(PARAMETER_VALUES[name])
        if name in ("async_fifo", "fifo"):
            # Extended values create separate drafts outside the registered test matrix.
            choices.update(DATA_WIDTH=(8, 16, 32, 64), DEPTH=(4, 8, 16, 32, 64, 128, 256))
        result.append(BuilderOption(template=name, title=str(labels["display_name"]), registered=True,
                                    summary=str(labels["summary"]), defaults=DEFAULT_PARAMETERS[name], choices=choices))
    result.extend(BuilderOption(template=name, title=item.title, summary=item.scope, registered=False)
                  for name, item in STARTERS.items())
    return result


class TemplatePreview(DesignModel):
    top: str
    rtl: str
    diff: str = ""
    path: str
    ports: tuple[DeclaredPort, ...]
    clocks: tuple[str, ...]
    package: Literal["legacy", "enhanced-v1", "experimental"]
    version: int
    base_checksum: str
    spec_checksum: str
    requirements: tuple[str, ...]
    cases: tuple[str, ...]
    formal: tuple[str, ...] = ()
    visible_tests: int = 0
    hidden_tests: int = 0
    lint_receipt: str | None = None
    checksum: str = ""


def _instantiate(text: str, defaults: dict[str, int], selected: dict[str, int]) -> str:
    for key, default in defaults.items():
        if selected[key] == default:
            continue
        pattern = rf"(?m)^(\s*parameter\s+integer\s+{key}\s*=\s*){default}\b"
        text, count = re.subn(pattern, lambda m: m[1] + str(selected[key]), text)
        if count != 1:
            raise PreconditionFailedError("模板参数声明已变化，请重新检查")
    return text


def _base(config: TemplateConfig) -> TemplatePreview:
    name = config.template
    option = next((option for option in builder_options() if option.template == name), None)
    params = config.parameters
    if option is None or params.keys() != option.defaults.keys() or any(
        value not in option.choices[key] for key, value in params.items()
    ):
        raise InvalidRequestError("请选择模板支持的参数组合")
    path = f"rtl/{name}.sv"
    if not option.registered:
        if config.enhanced:
            raise InvalidRequestError("实验模板没有登记验证包")
        starter = STARTERS[name]
        rtl = starter.render(name)
        return TemplatePreview(top=name, rtl=rtl, path=path, ports=starter.ports(), version=1,
                               base_checksum=text_digest(rtl), spec_checksum=stable_digest(option.model_dump()),
                               package="experimental", requirements=(starter.scope,), cases=starter.checks,
                               clocks=("clk · rst ↑ sync",))

    registered = all(value in PARAMETER_VALUES[name][key] for key, value in params.items())
    package = "enhanced-v1" if config.enhanced or params != option.defaults else "legacy"
    root = repository_root()
    profile = get_design_profile(name, root=root, verification_package=package,
                                 parameters=params if registered else option.defaults)
    spec = load_registered_spec(profile, root=root)
    base = read_repository_file(root, profile.golden_rtl).decode("utf-8")
    rtl = _instantiate(base, option.defaults, params)
    ports = tuple(DeclaredPort(name=p.name, direction=p.direction,
                               width=params["DATA_WIDTH"] if name in ("async_fifo", "fifo")
                               and p.name in ("din", "dout") else p.width) for p in profile.ports)
    return TemplatePreview(
        top=name, path=path, rtl=rtl, version=spec.version, spec_checksum=profile.spec_checksum,
        base_checksum=text_digest(base), package=package if registered else "experimental",
        ports=ports, clocks=tuple(f"{c.clock} · {c.reset} · active {c.reset_active} · {c.reset_timing}"
                                  for c in profile.clocks),
        requirements=tuple(item.statement for item in spec.functional_requirements) if registered else (
            "Custom FIFO. Validate data width, pointer wrap, reset and simultaneous access independently.",),
        cases=tuple(f"{item.condition} → {item.expected}" for item in spec.corner_cases) if registered else (
            "Fill, overflow, drain, underflow", "Wrap pointers twice", "Read and write at both boundaries",
            "Reset with pending data"),
        formal=tuple(task.name for task in profile.formal_tasks) if registered else (),
        visible_tests=sum(s.expected_tests for s in profile.suites("visible")) if registered else 0,
        hidden_tests=sum(s.expected_tests for s in profile.suites("hidden")) if registered else 0,
    )


def preview(selection: TemplateSelection) -> TemplatePreview:
    view = _base(selection.config)
    suggestion = selection.suggestion
    if suggestion:
        from app.agent.prompt_guard import assert_no_secrets
        assert_no_secrets(suggestion.model_dump_json())
        if not suggestion.original and suggestion.replacement:
            raise InvalidRequestError("缺少原始 RTL 片段")
        if suggestion.original:
            from app.design.region_advice import apply_template_edit

            rtl, diff = apply_template_edit(view.path, view.rtl, suggestion.original, suggestion.replacement)
            view = view.model_copy(update={"rtl": rtl, "diff": diff})
    if text_digest(view.rtl) == LINT_INPUTS.get(selection.config.template):
        view = view.model_copy(update={"lint_receipt": LINT_COMMAND + "\n" + LINT_OUTPUT})
    checksum = stable_digest({"selection": selection.model_dump(mode="json", exclude={"checksum"}),
                              "preview": view.model_dump(mode="json")})
    return view.model_copy(update={"checksum": checksum})


def materialize(design_id: str, request: ReviewedTemplate, store: ArtifactStore) -> SourceDraft:
    from app.design.service import design_namespace

    view = preview(request)
    if request.checksum != view.checksum:
        raise PreconditionFailedError("规格或源码已变化，请重新预览")
    config = request.config
    namespace = design_namespace(design_id)
    rtl = store.put_bytes(run_id=namespace, name="source_" + text_digest(view.rtl)[7:],
                          data=view.rtl.encode(), kind=ArtifactKind.RTL, filename=f"{view.top}.sv")
    file = SourceFile(path=view.path, artifact=rtl, size_bytes=rtl.size_bytes, file_digest=text_digest(view.rtl))
    plan = {"schema": 1, "config": config.model_dump(), "status": "unverified",
            "review": view.model_dump(exclude={"rtl"}), "rtl_checksum": rtl.checksum,
            "proposed_cases": request.suggestion.cases if request.suggestion else []}
    assets: list[SourceAsset] = []

    def attach(name: str, role: str, kind: ArtifactKind, content: str) -> None:
        ref = store.put_bytes(run_id=namespace, name="builder_" + text_digest(content)[7:],
                              data=content.encode(), kind=kind, filename=name)
        assets.append(SourceAsset(path=f"verification/{name}", role=role, artifact=ref,
                                  size_bytes=ref.size_bytes, checksum=text_digest(content)))

    attach("plan.json", "verification_config", ArtifactKind.SPEC, json.dumps(plan, ensure_ascii=False, indent=2))
    if request.suggestion:
        attach("candidate_tb.sv", "testbench", ArtifactKind.TESTBENCH, request.suggestion.testbench)
        attach("candidate_sva.sv", "assertion", ArtifactKind.FORMAL, request.suggestion.assertions)
    return SourceDraft(
        design_id=design_id, top_module=view.top, entry_file=view.path, compile_order=(view.path,),
        files=(file,), parameters=config.parameters, declared_ports=view.ports, assets=tuple(assets),
        design_configuration=DesignConfiguration(
            verification_package=view.package,
            synthesis=SynthesisConfig(clock_period_ns=config.clock_period_ns) if config.clock_period_ns else None,
        ),
    )
