/**
 * 结论判定：与服务端规则逐条对应，前端只重算、不改进。
 *
 * 服务端 ``SimulationEvidenceV2.passed`` 要求：退出码 0、未超时、tests 等于
 * expected_tests、failures 与 skipped 均为 0。缺任何一条都不算通过。
 */
import type {
  ArtifactRef, CoverageEvidence, CoverageMetric, RunStatus, Scene, SceneManifest, SimulationEvidence, SimulationStatus,
} from "../api/types";

export const TERMINAL_RUN_STATUSES: readonly RunStatus[] = [
  "PASSED",
  "FAILED",
  "BLOCKED",
  "INTERRUPTED",
  "ERROR",
];

export function isTerminal(status: RunStatus): boolean {
  return TERMINAL_RUN_STATUSES.includes(status);
}

export function simulationPassed(simulation: SimulationEvidence): boolean {
  const additional = simulation.additional_suites ?? [];
  const suites = [simulation, ...additional];
  if (additional.length && (
    suites.some((suite) => !suite.suite) ||
    new Set(suites.map((suite) => suite.suite)).size !== suites.length ||
    additional.some((suite) => (suite.additional_suites?.length ?? 0) > 0 ||
      suite.bundle_digest !== simulation.bundle_digest)
  )) return false;
  return suites.every((suite) => {
    const expectedIds = suite.expected_test_ids ?? [];
    const actualIds = suite.test_ids ?? [];
    const inventoryMatches = !expectedIds.length || (
      !!suite.suite && expectedIds.length === suite.expected_tests &&
      new Set(expectedIds).size === expectedIds.length && actualIds.length === suite.tests &&
      new Set(actualIds).size === actualIds.length && actualIds.every((id) => expectedIds.includes(id))
    );
    return Number.isSafeInteger(suite.tests) && suite.tests > 0 &&
      suite.exit_code === 0 && suite.timed_out === false && suite.tests === suite.expected_tests &&
      suite.failures === 0 && suite.skipped === 0 && inventoryMatches;
  });
}

/** 覆盖率只在 total > 0 时有意义；没有可覆盖点时返回 null，不显示 0%。 */
export function coveragePercent(metric: CoverageMetric): number | null {
  if (!Number.isSafeInteger(metric.total) || !Number.isSafeInteger(metric.hit) ||
      metric.total <= 0 || metric.hit < 0 || metric.hit > metric.total) {
    return null;
  }
  return (100 * metric.hit) / metric.total;
}

/** 旧 passed 保留计数语义，新版要求每个登记 suite 都有真实执行证据。 */
export function coverageExecutionPassed(coverage: CoverageEvidence): boolean {
  if (coverage.schema_version !== 3) {
    return coverage.results_xml?.kind === "RESULTS_XML" && coverage.execution?.kind === "REPORT" &&
      coverage.tests > 0 && coverage.tests === coverage.expected_tests && coverage.failures === 0 &&
      coverage.skipped === 0 && coverage.exit_code === 0 && coverage.timed_out === false;
  }
  const suites = coverage.suites ?? [];
  return coverage.execution_passed === true && suites.length > 0 &&
    new Set(suites.map((suite) => suite.suite)).size === suites.length && suites.every((suite) => {
      const sim = suite.simulation;
      return suite.status === "PASSED" && sim !== null && sim.suite === suite.suite &&
        sim.expected_tests === suite.expected_tests && sim.results_xml.kind === "RESULTS_XML" &&
        sim.execution.kind === "REPORT" && sim.results_xml.run_id === sim.execution.run_id &&
        sim.bundle_digest === coverage.bundle_digest && sim.verification_digest === coverage.verification_digest &&
        (sim.additional_suites?.length ?? 0) === 0 && simulationPassed(sim);
    });
}

/** 质量结论仅来自匹配当前政策及逐 suite 真实指标的归档评估。 */
export function coverageQualityLabel(coverage: CoverageEvidence): string {
  const quality = coverage.quality;
  const policy = coverage.policy;
  if (coverage.schema_version !== 3 || !quality || !policy) return "legacy / unknown";
  if (quality.status !== "evaluated") return quality.status;
  const suites = coverage.suites ?? [];
  if (!suites.length || quality.policy.mode !== policy.mode ||
      quality.policy.functional_required !== policy.functional_required || suites.some((suite) =>
        suite.measurement_status !== "evaluated" || suite.report?.kind !== "REPORT" ||
        !suite.line || !suite.toggle || coveragePercent(suite.line) === null || coveragePercent(suite.toggle) === null)) return "unknown";
  const thresholds = policy.thresholds;
  const checks = quality.metric_checks;
  if (thresholds && (checks.length !== suites.length || checks.some((check, index) => {
    if (check.thresholds.line_min !== thresholds.line_min || check.thresholds.toggle_min !== thresholds.toggle_min) return true;
    const suite = suites[index];
    if (!suite?.line || !suite?.toggle) return true;
    const line = thresholds.line_min == null ? null : coveragePercent(suite.line)! >= thresholds.line_min;
    const toggle = thresholds.toggle_min == null ? null : coveragePercent(suite.toggle)! >= thresholds.toggle_min;
    return check.line_pass !== line || check.toggle_pass !== toggle || check.passed !== (line !== false && toggle !== false);
  }))) return "unknown";
  if (!thresholds && checks.length) return "unknown";
  if (policy.functional_required) {
    const sim = suites[0]?.simulation;
    const functional = sim?.functional;
    if (!sim || !functional || functional.status !== "evaluated" || functional.report?.kind !== "REPORT" ||
        functional.bundle_digest !== coverage.bundle_digest || functional.verification_digest !== coverage.verification_digest ||
        !Number.isSafeInteger(functional.mandatory_total) || functional.mandatory_total <= 0 || functional.hit === null ||
        functional.hit + functional.missing_bins.length !== functional.mandatory_total ||
        quality.functional_pass !== (functional.hit === functional.mandatory_total)) return "unknown";
  } else if (quality.functional_pass !== null) return "unknown";
  if (!checks.length && !policy.functional_required) return "unknown";
  const passed = checks.every((check) => check.passed) && quality.functional_pass !== false;
  return quality.passed === passed ? passed ? "evaluated / met" : "evaluated / not met" : "unknown";
}

/** 仅按登记轴展开固定分母；不产生执行事件或覆盖命中。 */
export function sceneBins(scene: Scene): string[] {
  const names = Object.keys(scene.bin_axes).sort();
  if (!names.length || names.length > 5) return [];
  let values: string[] = [scene.id];
  for (const name of names) {
    const axis = scene.bin_axes[name];
    if (!/^[a-z][a-z0-9_]*$/.test(name) || !axis?.length || new Set(axis).size !== axis.length ||
        axis.some((value) => !/^[a-z0-9_]+$/.test(value)) || values.length * axis.length > 4096) return [];
    values = values.flatMap((prefix) => axis.map((value) => `${prefix}/${name}=${value}`));
  }
  return values;
}

/** 只有归档矩阵及候选/验证身份一致的真实报告才可展示命中。 */
export function functionalCoverageForMatrix(
  matrix: SceneManifest, simulation: SimulationEvidence | null | undefined,
  source: ArtifactRef | null | undefined,
): { total: number; hit: number; missing: Set<string> } | null {
  const coverage = simulation?.functional;
  if (!simulation || !coverage || !source || source.kind !== "REPORT" ||
      coverage.status !== "evaluated" || !coverage.report || coverage.report.kind !== "REPORT" ||
      !/^sha256:[0-9a-f]{64}$/.test(source.checksum) ||
      !/^sha256:[0-9a-f]{64}$/.test(simulation.bundle_digest ?? "") ||
      !/^sha256:[0-9a-f]{64}$/.test(simulation.verification_digest ?? "") ||
      coverage.report.run_id !== simulation.execution.run_id ||
      coverage.scene_manifest_checksum !== source.checksum || simulation.suite !== matrix.suite ||
      !simulation.bundle_digest || coverage.bundle_digest !== simulation.bundle_digest ||
      !simulation.verification_digest || coverage.verification_digest !== simulation.verification_digest) return null;
  const groups = matrix.scenes.map(sceneBins);
  if (matrix.scenes.length !== 6 || new Set(matrix.scenes.map((scene) => scene.id)).size !== 6 ||
      groups.some((bins) => !bins.length)) return null;
  const bins = groups.flat();
  const missing = new Set(coverage.missing_bins);
  if (coverage.mandatory_total !== bins.length || !Number.isSafeInteger(coverage.hit) ||
      coverage.hit === null || coverage.hit < 0 || missing.size !== coverage.missing_bins.length ||
      [...missing].some((bin) => !bins.includes(bin)) || coverage.hit + missing.size !== bins.length) return null;
  return { total: bins.length, hit: coverage.hit, missing };
}

export function simulationStatusLabel(status: SimulationStatus): string {
  switch (status) {
    case "PASSED":
      return "Simulation PASSED";
    case "FAILED":
      return "Simulation FAILED";
    default:
      return "Simulation UNKNOWN";
  }
}
