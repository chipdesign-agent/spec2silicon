"""独立串行 mutation 执行器；不调用冻结 campaign，也不消费候选 RTL 做变换。"""
from __future__ import annotations

import json
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from app.errors import ChipDesignError, ConfigurationError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.rtl_bundle import BundleTextInput, RTLBundle, SourceText
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRun
from app.tools.eda.results_xml import parse_results_xml, validate_test_inventory
from app.tools.eda.rtl_bundle import read_bundle, store_bundle, store_registered_bundle
from app.verification.mutation_v2.catalog import registered_plan
from app.verification.mutation_v2.models import (
    MutationControl, MutationEntry, MutationEvidence, MutationPolicy, MutationSuiteResult, classify_suites,
)
from app.verification.packages.scenes import load_scene_manifest
from app.workflow.v2.contracts import stable_digest
from app.workflow.v2.registry import DesignProfile, TestSuite


class MutationSimulationRunner(Protocol):
    def run(self, *, run_id: str, rtl: str, seed: int, expected_tests: int,
            timeout_s: float, waves: bool, testbench: str, coverage: bool,
            assertions: Path | None, bundle: RTLBundle, verification_package: str,
            verification_files: tuple[Path, ...], verification_digest: str) -> SimulationRun: ...


def private_mutation_run_id() -> str:
    """私有子命名空间不写入普通 API run 状态库，也不返回给用户。"""
    return f"private-mutation-{uuid.uuid4().hex}"


class MutationRunner:
    def __init__(self, runner: MutationSimulationRunner, store: ArtifactStore, *, root: Path,
                 profile: DesignProfile, seed: int, timeout_s: float) -> None:
        self.runner = runner
        self.store = store
        self.root = root.resolve()
        self.profile = profile
        self.seed = seed
        self.timeout_s = timeout_s

    def _archive(self, private_run: str, name: str, payload: dict) -> ArtifactRef:
        return self.store.put_json(run_id=private_run, name=name, payload=payload,
                                   kind=ArtifactKind.REPORT, filename=f"{name}.json")

    def _suite(self, private_run: str, bundle: RTLBundle, suite: TestSuite, *,
               files: tuple[Path, ...], digest: str,
               expected_ids: tuple[str, ...] = ()) -> tuple[MutationSuiteResult, tuple[str, ...]]:
        common = dict(suite=suite.module, visibility=suite.visibility, expected_tests=suite.expected_tests,
                      bundle_digest=bundle.digest, verification_digest=digest)
        refs: list[ArtifactRef] = []
        native: dict = {}
        inventory: tuple[str, ...] = ()
        try:
            example = self.root / "examples" / self.profile.design
            entry = self.store.path_of(bundle.entry).resolve()
            if not entry.is_relative_to(self.root):
                raise ConfigurationError("变异暂存文件超出仓库")
            rtl = "/".join([".."] * len(example.relative_to(self.root).parts)
                           + list(entry.relative_to(self.root).parts))
            bench = Path(suite.path).relative_to(example.relative_to(self.root)).as_posix()
            run = self.runner.run(
                run_id=private_run, rtl=rtl, seed=self.seed, expected_tests=suite.expected_tests,
                timeout_s=self.timeout_s, waves=False, testbench=bench, coverage=False,
                assertions=None, bundle=bundle, verification_package="enhanced-v1",
                verification_files=files, verification_digest=digest,
            )
            refs.extend(run.retained_artifacts)
            refs.extend(ref for ref in (run.summary.results_xml, run.summary.log, run.run_configuration,
                                        run.failure_window, run.functional_coverage) if ref is not None)
            execution_path = run.results_path.parent / "execution.json"
            execution_ref = self.store.put_file(
                run_id=private_run, name=f"{suite.module}_execution", source=execution_path,
                kind=ArtifactKind.REPORT, filename="execution.json",
            )
            refs.append(execution_ref)
            execution = ExecutionResult.model_validate_json(self.store.read_bytes(execution_ref))
            if execution != run.execution or execution.command_key != "make.bundle_sim":
                raise SimulationResultError("执行报告不属于本次固定 bundle 仿真调用")
            native = dict(results_xml=run.summary.results_xml, execution=execution_ref,
                          configuration=run.run_configuration, exit_code=execution.exit_code,
                          timed_out=execution.timed_out)
            if run.bundle_digest != bundle.digest or run.run_configuration is None:
                raise SimulationResultError("实际执行没有匹配的 bundle 身份")
            configuration = json.loads(self.store.read_bytes(run.run_configuration))
            expected = dict(design=self.profile.design, verification_package="enhanced-v1",
                            parameters=self.profile.parameter_values, suite=suite.module,
                            visibility=suite.visibility, seed=self.seed, bundle_digest=bundle.digest,
                            verification_digest=digest, coverage=False, trace="none")
            if any(configuration.get(key) != value for key, value in expected.items()):
                raise SimulationResultError("实际配置不属于该参数/包/suite/候选")
            # 仅解析工具 XML，不读取隐藏测试源码；原始 failure/error 文本留在私有归档。
            xml = self.store.path_of(run.summary.results_xml)
            if not 0 < run.summary.results_xml.size_bytes <= 16 * 1024 * 1024:
                raise SimulationResultError("原生 XML 缺失或超过大小预算")
            data = self.store.read_bytes(run.summary.results_xml)
            if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
                raise SimulationResultError("XML 不允许外部声明")
            root = ET.fromstring(data)
            cases = tuple(root.iter("testcase"))
            inventory = tuple(case.get("name", "") for case in cases)
            if (len(inventory) != suite.expected_tests or not all(inventory)
                    or len(set(inventory)) != len(inventory)
                    or any(case.get("classname") != suite.module for case in cases)):
                raise SimulationResultError("原生 XML 的计数或 suite 标识不匹配")
            ids = expected_ids or suite.test_ids
            if ids:
                inventory = validate_test_inventory(xml, suite=suite.module, expected_ids=ids)
            counts = parse_results_xml(xml)
            if counts != run.summary.counts:
                raise SimulationResultError("Runner 摘要与归档原生 XML 不一致")
            native.update(tests=counts.tests, failures=counts.failures, skipped=counts.skipped)
            if execution.timed_out:
                verdict, reason = "TIMEOUT", "MUTATION_TIMEOUT"
            elif any(case.find("error") is not None for case in cases):
                verdict, reason = "INVALID", "MUTATION_TEST_ERROR"
            elif counts.tests != suite.expected_tests or counts.skipped:
                verdict, reason = "INVALID", "MUTATION_TEST_INCOMPLETE"
            elif counts.failures and execution.exit_code in {0, 1, 2}:
                verdict, reason = "KILLED", None
            elif not counts.failures and execution.exit_code == 0:
                verdict, reason = "SURVIVED", None
            else:
                verdict, reason = "INVALID", "MUTATION_PROCESS_ERROR"
            result = MutationSuiteResult(**common, **native, verdict=verdict, reason_code=reason,
                                         artifacts=tuple(refs))
        except (ChipDesignError, OSError, ValueError, ET.ParseError, ValidationError) as exc:
            code = exc.code if isinstance(exc, ChipDesignError) else "MUTATION_EVIDENCE_INVALID"
            context = exc.to_dict() if isinstance(exc, ChipDesignError) else {"reason_code": code}
            failure_ref = self._archive(private_run, f"{suite.module}_rejected", context)
            refs.append(failure_ref)
            if isinstance(exc, ChipDesignError):
                for payload in exc.context.get("artifacts", ()):
                    ref = ArtifactRef.model_validate(payload)
                    if ref.run_id != private_run:
                        raise ConfigurationError("失败原始证据不属于私有执行")
                    refs.append(ref)
            blocked = code in {"NOT_INSTALLED", "LICENSE_UNAVAILABLE", "UNSUPPORTED", "ISOLATION_UNAVAILABLE"}
            timed_out = native.get("timed_out", False) or (
                isinstance(exc, ChipDesignError) and exc.context.get("timed_out") is True
            )
            verdict = "BLOCKED" if blocked else "TIMEOUT" if timed_out else "INVALID"
            result = MutationSuiteResult(**common, **native, verdict=verdict, reason_code=code,
                                         artifacts=tuple(refs))
        return result, inventory

    def run(self, *, run_id: str, candidate: RTLBundle, policy: MutationPolicy,
            verification_files: tuple[Path, ...], verification_digest: str,
            specification_digest: str, environment_digest: str,
            environment_known: bool) -> MutationEvidence:
        if self.profile.verification_package != "enhanced-v1":
            raise ConfigurationError("独立变异只能显式用于 enhanced-v1")
        if candidate.top != self.profile.design or candidate.parameters != self.profile.parameter_values:
            raise ConfigurationError("变异评估关联候选与当前 Profile 不一致")
        plan = registered_plan(self.profile.design, self.profile.parameter_values)
        scenes = load_scene_manifest(self.root / self.profile.scene_manifest)
        if not {item.scene for item in plan.transforms} <= {item.id for item in scenes.scenes}:
            raise ConfigurationError("变换必须关联已登记公开场景")
        private_run = private_mutation_run_id()
        self._archive(private_run, "plan", plan.model_dump(mode="json"))
        suites = (*self.profile.suites("visible"), *self.profile.suites("hidden"))
        controls: list[MutationSuiteResult] = []
        inventories: dict[str, tuple[str, ...]] = {}
        golden = None
        blocked_reason = "MUTATION_CONTROL_FAILED"
        try:
            golden = store_registered_bundle(
                self.store, private_run, root=self.root, top=self.profile.top,
                entry=self.profile.golden_rtl, sources=self.profile.golden_sources,
                parameters=self.profile.parameter_values,
            )
            for suite in suites:
                result, ids = self._suite(private_run, golden, suite,
                                          files=verification_files, digest=verification_digest)
                controls.append(result)
                inventories[suite.module] = ids
        except (ChipDesignError, OSError, ValueError) as exc:
            blocked_reason = exc.code if isinstance(exc, ChipDesignError) else "MUTATION_CONTROL_INVALID"
            self._archive(private_run, "control_error", {"reason_code": blocked_reason})
        control_ref = self._archive(private_run, "control", {
            "golden": None if golden is None else golden.model_dump(mode="json"),
            "suites": [item.model_dump(mode="json") for item in controls],
        })
        control_passed = len(controls) == len(suites) and all(item.verdict == "SURVIVED" for item in controls)
        control = MutationControl(
            status="PASSED" if control_passed else "BLOCKED",
            golden_digest=None if golden is None else golden.digest, expected_suites=len(suites),
            completed_suites=sum(item.verdict in {"KILLED", "SURVIVED"} for item in controls),
            evidence_digest=control_ref.checksum, reason_code=None if control_passed else blocked_reason,
        )
        entries: list[MutationEntry] = []
        for transform in plan.transforms:
            mutated = None
            records: tuple[MutationSuiteResult, ...] = ()
            verdict, reason = "BLOCKED", blocked_reason
            if control_passed and golden is not None:
                try:
                    texts = read_bundle(self.store, golden)
                    texts[transform.path] = transform.apply(texts[transform.path])
                    mutated = store_bundle(self.store, private_run, BundleTextInput(
                        top=golden.top, entry_file=golden.entry_file, include_dirs=golden.include_dirs,
                        parameters=golden.parameters, files=tuple(SourceText(
                            path=item.path, role=item.role, text=texts[item.path],
                        ) for item in golden.files),
                    ))
                    records = tuple(self._suite(
                        private_run, mutated, suite, files=verification_files, digest=verification_digest,
                        expected_ids=inventories[suite.module],
                    )[0] for suite in suites)
                    verdict = classify_suites(records)
                    reason = None if verdict in {"KILLED", "SURVIVED"} else f"MUTATION_{verdict}"
                except (ChipDesignError, OSError, ValueError, KeyError) as exc:
                    verdict, reason = "INVALID", "MUTATION_TRANSFORM_INVALID"
                    self._archive(private_run, f"{transform.id}_error", {
                        "reason_code": exc.code if isinstance(exc, ChipDesignError) else reason,
                    })
            raw = self._archive(private_run, transform.id, {
                "transform": transform.model_dump(mode="json"),
                "candidate": None if mutated is None else mutated.model_dump(mode="json"),
                "verdict": verdict, "reason_code": reason,
                "suites": [item.model_dump(mode="json") for item in records],
            })
            entries.append(MutationEntry(
                id=transform.id, category=transform.category, scene=transform.scene,
                verdict=verdict, candidate_digest=None if mutated is None else mutated.digest,
                evidence_digest=raw.checksum, reason_code=reason,
            ))
        complete = control_passed and all(item.verdict in {"KILLED", "SURVIVED"} for item in entries)
        killed = sum(item.verdict == "KILLED" for item in entries)
        public = dict(
            kind="mutation", schema_version=1, design=self.profile.design, verification_package="enhanced-v1",
            parameters=self.profile.parameter_values, bundle_digest=candidate.digest,
            specification_digest=specification_digest, verification_digest=verification_digest,
            environment_digest=environment_digest, environment_known=environment_known,
            plan_digest=plan.digest, policy=policy.model_dump(mode="json"), control=control.model_dump(mode="json"),
            entries=[item.model_dump(mode="json") for item in entries],
            quality_status="evaluated" if complete else "unknown",
            quality_passed=(100.0 * killed / 8 >= policy.minimum_score
                            if complete and policy.minimum_score is not None else None),
            total=8, readable=sum(item.verdict in {"KILLED", "SURVIVED"} for item in entries), killed=killed,
            score=100.0 * killed / 8 if complete else None, simulation_pass=False,
            raw_evidence_access="private", equivalence_proven=False,
        )
        report = self.store.put_json(run_id=run_id, name=f"{self.profile.design}_v2_mutation",
                                     payload=public, kind=ArtifactKind.REPORT, filename="mutation_report.json")
        fields = {key: value for key, value in public.items() if key in MutationEvidence.model_fields}
        return MutationEvidence(**fields, report=report)
