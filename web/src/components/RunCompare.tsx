/**
 * 两次运行的事实对照：逐条并排显示已存储字段，不做任何「改善/退化」推断。
 *
 * 数据全部来自 /v2/runs/{id}；缺报告或缺请求的一侧显示 —，不补默认值。
 * 正式的回归结论仍以服务端 baseline 比较为准，本视图只帮助肉眼定位差异。
 */
import { useEffect, useState } from "react";

import type { ApiClient } from "../api/client";
import type { RunDetail, RunRequest, StageName } from "../api/types";
import { errorMessage } from "../lib/errors";
import { elapsedSeconds, formatDurationSeconds } from "../lib/format";
import { STAGE_LABELS, STAGE_ORDER, groupStages, type StageGroup } from "../lib/stages";
import { StatusBadge } from "./StatusBadge";

type LoadState =
  | { phase: "loading" }
  | { phase: "ready"; left: RunDetail; right: RunDetail }
  | { phase: "error"; message: string };

function requestValue(request: RunRequest | null, key: string): string {
  if (!request) {
    return "—";
  }
  switch (key) {
    case "design":
      return request.design;
    case "rtl":
      if (request.rtl) {
        return request.rtl.kind === "inline"
          ? `inline (${request.rtl.text.length} chars)`
          : request.rtl.kind;
      }
      return request.resume ? "inherited from base run" : "registered";
    case "verification_package":
      return request.verification_package ?? "legacy";
    case "parameters":
      return request.parameters ? JSON.stringify(request.parameters) : "unknown";
    case "spec_source":
      return request.spec_source;
    case "llm_mode":
      return request.llm_mode ?? "server default";
    case "requirement":
      return request.requirement;
  }
  const options = request.options ?? null;
  if (!options) {
    return "server default";
  }
  switch (key) {
    case "seed":
      return String(options.seed);
    case "timeout_s":
      return `${options.timeout_s}s`;
    case "max_debug_attempts":
      return String(options.max_debug_attempts);
    case "trace_format":
      return options.trace_format;
    case "assertions":
      return String(options.assertions);
    case "coverage":
      return String(options.coverage);
    case "coverage_policy":
      return options.coverage_policy ? JSON.stringify(options.coverage_policy) : "legacy/unknown";
    case "mutation":
      return options.mutation === undefined ? "legacy/unknown" : String(options.mutation);
    case "mutation_policy":
      return options.mutation_policy ? JSON.stringify(options.mutation_policy) : "legacy/unknown";
    case "formal_tasks":
      return options.formal_tasks.length > 0 ? options.formal_tasks.join(", ") : "none";
    case "synth":
      return String(options.synth);
    case "schematic":
      return String(options.schematic);
    case "backend":
      return String(options.backend);
    case "pdk_id":
      return options.pdk_id ?? "—";
    default:
      return "—";
  }
}

const OPTION_KEYS: readonly string[] = [
  "design",
  "verification_package",
  "parameters",
  "rtl",
  "spec_source",
  "llm_mode",
  "seed",
  "timeout_s",
  "max_debug_attempts",
  "trace_format",
  "assertions",
  "coverage",
  "coverage_policy",
  "mutation",
  "mutation_policy",
  "formal_tasks",
  "synth",
  "schematic",
  "backend",
  "pdk_id",
];

function stageOf(groups: readonly StageGroup[], stage: StageName): StageGroup | undefined {
  return groups.find((group) => group.stage === stage);
}

function unionStages(left: readonly StageGroup[], right: readonly StageGroup[]): StageName[] {
  const seen = new Set<StageName>();
  for (const group of [...left, ...right]) {
    seen.add(group.stage);
  }
  // 统一按 STAGE_ORDER 排序，而不是按某次运行的出现顺序。
  return STAGE_ORDER.filter((stage) => seen.has(stage));
}

/** 两侧都有 checksum 时才比较；缺失就显示 —，不把“没有”当成“变化”。 */
function checksumLabel(left?: string | null, right?: string | null): string {
  if (!left || !right) {
    return "—";
  }
  return left === right ? "same" : "different";
}

export function incomparableReasons(left: RunDetail, right: RunDetail): string[] {
  const a = left.report;
  const b = right.report;
  const reasons: string[] = [];
  if (!a || !b) return ["A stored report is missing."];
  if (a.design !== b.design) reasons.push("Designs differ.");
  if ((a.verification_package ?? "legacy") !== (b.verification_package ?? "legacy")) reasons.push("Verification packages differ.");
  if (!a.parameters || !b.parameters) reasons.push("Parameter identities are unknown.");
  else if (Object.keys(a.parameters).length !== Object.keys(b.parameters).length
      || Object.entries(a.parameters).some(([key, value]) => b.parameters?.[key] !== value)) reasons.push("Parameter configurations differ.");
  if (!a.verification_identity || !b.verification_identity) reasons.push("Complete verification fingerprints are unavailable.");
  else {
    if (a.verification_identity.environment_complete !== true || b.verification_identity.environment_complete !== true) reasons.push("Actual execution environment is unknown.");
    if (a.verification_identity.specification_digest !== b.verification_identity.specification_digest) reasons.push("Specification semantics differ.");
    if (a.verification_identity.verification_digest !== b.verification_identity.verification_digest) reasons.push("Verification dependencies or execution conditions differ.");
  }
  if (a.resumed_from || b.resumed_from) reasons.push("Partial runs contain different execution scope; consult their base evidence.");
  return reasons;
}

interface RunCompareProps {
  client: ApiClient;
  runIds: readonly [string, string];
  onClose: () => void;
}

export function RunCompare({ client, runIds, onClose }: RunCompareProps) {
  const [state, setState] = useState<LoadState>({ phase: "loading" });
  // 依赖拆到两个字符串：调用方每次渲染都会新建数组，直接依赖 runIds 会重复拉取。
  const [leftId, rightId] = runIds;

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setState({ phase: "loading" });

    Promise.all([client.getRun(leftId, controller.signal), client.getRun(rightId, controller.signal)])
      .then(([left, right]) => {
        if (!cancelled) {
          setState({ phase: "ready", left, right });
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled && !(cause instanceof DOMException && cause.name === "AbortError")) {
          setState({ phase: "error", message: errorMessage(cause) });
        }
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [client, leftId, rightId]);

  return (
    <section className="compare-panel" aria-label="Run comparison">
      <header className="row compare-head">
        <strong>Compare runs</strong>
        <span className="muted">
          Field-by-field view of the two stored records. No pass/fail inference is applied here.
        </span>
        <button type="button" className="link-button" onClick={onClose}>
          Close
        </button>
      </header>

      {state.phase === "loading" ? <p className="muted">Loading both runs…</p> : null}
      {state.phase === "error" ? <p className="inline-error">{state.message}</p> : null}

      {state.phase === "ready" ? (
        (() => {
          const { left, right } = state;
          const leftGroups = left.report ? groupStages(left.report.stages) : [];
          const rightGroups = right.report ? groupStages(right.report.stages) : [];
          const stages = unionStages(leftGroups, rightGroups);
          const reasons = incomparableReasons(left, right);
          const identities = (run: RunDetail): Array<[string, string]> => [
            ["Bundle digest", run.report?.rtl_bundle?.digest ?? "legacy/unknown"],
            ["Verification digest", run.report?.verification_identity?.verification_digest ?? "unknown"],
            ["Candidate digest", run.report?.verification_identity?.candidate_digest ?? "unknown"],
            ["Actual environment", run.report?.verification_identity?.environment_complete === true ? "identity available" : "unknown"],
            ["Base run", run.report?.resumed_from?.base_run_id ?? "none"],
          ];
          const leftIdentity = identities(left);
          const rightIdentity = identities(right);
          const duration = (run: RunDetail) => {
            const seconds = elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at);
            return seconds === null ? "—" : formatDurationSeconds(seconds);
          };

          return (
            <div className="stack">
              {reasons.length ? <div className="verdict-warning">Not directly comparable:<ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div> :
                <p className="muted">Matching verification scope. This view still makes no improvement or regression claim.</p>}
              <table className="table">
                <thead>
                  <tr>
                    <th>Field</th>
                    <th className="mono">{left.run_id}</th>
                    <th className="mono">{right.run_id}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="muted">Status</td>
                    <td>
                      <StatusBadge status={left.status} />
                    </td>
                    <td>
                      <StatusBadge status={right.status} />
                    </td>
                  </tr>
                  <tr>
                    <td className="muted">Simulation verdict</td>
                    <td>{left.report?.simulation_status ?? "—"}</td>
                    <td>{right.report?.simulation_status ?? "—"}</td>
                  </tr>
                  <tr>
                    <td className="muted">Counts</td>
                    <td className="mono">{left.counts ?? "—"}</td>
                    <td className="mono">{right.counts ?? "—"}</td>
                  </tr>
                  <tr>
                    <td className="muted">Duration</td>
                    <td>{duration(left)}</td>
                    <td>{duration(right)}</td>
                  </tr>
                  <tr>
                    <td className="muted">Artifacts</td>
                    <td>{left.artifact_count}</td>
                    <td>{right.artifact_count}</td>
                  </tr>
                  {leftIdentity.map(([key, value], index) => <tr key={key}><td className="muted">{key}</td><td className="mono">{value}</td><td className="mono">{rightIdentity[index]?.[1] ?? "unknown"}</td></tr>)}
                  {OPTION_KEYS.map((key) => {
                    const leftValue = requestValue(left.request, key);
                    const rightValue = requestValue(right.request, key);
                    return (
                      <tr key={key} className={leftValue === rightValue ? undefined : "compare-diff"}>
                        <td className="muted">{key}</td>
                        <td className="mono">{leftValue}</td>
                        <td className="mono">{rightValue}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              <table className="table">
                <thead>
                  <tr>
                    <th>Stage</th>
                    <th>Left</th>
                    <th>Right</th>
                    <th>Candidate identity</th>
                  </tr>
                </thead>
                <tbody>
                  {stages.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="muted">
                        Neither run has a stored report, so no stage results can be compared.
                      </td>
                    </tr>
                  ) : (
                    stages.map((stage) => {
                      const leftStage = stageOf(leftGroups, stage)?.final;
                      const rightStage = stageOf(rightGroups, stage)?.final;
                      const bundled = Boolean(left.report?.rtl_bundle || right.report?.rtl_bundle);
                      const checksum = checksumLabel(bundled ? leftStage?.bundle_digest : leftStage?.rtl_checksum,
                                                     bundled ? rightStage?.bundle_digest : rightStage?.rtl_checksum);
                      return (
                        <tr key={stage} className={leftStage?.status === rightStage?.status ? undefined : "compare-diff"}>
                          <td>{STAGE_LABELS[stage]}</td>
                          <td>{leftStage ? <StatusBadge status={leftStage.status} /> : "not_run"}</td>
                          <td>{rightStage ? <StatusBadge status={rightStage.status} /> : "not_run"}</td>
                          <td className={checksum === "different" ? undefined : "muted"}>{checksum}</td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          );
        })()
      ) : null}
    </section>
  );
}
