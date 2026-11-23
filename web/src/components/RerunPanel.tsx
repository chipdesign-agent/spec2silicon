/**
 * 阶段级续跑：以当前 run 为 base，从 design / verify / eda 之一重新起跑。
 *
 * 三条刻意边界：
 *
 * * 只提交入口阶段与覆盖项。需求、规格、依赖清单由服务端从 base run 读取，
 *   这里不构造任何 ArtifactRef —— 与 API 的输入收敛原则一致。
 * * 改 RTL 只给 design 入口。换了 RTL 就必须重跑 lint 与仿真，否则后面几段
 *   会拿旧证据替新 RTL 背书；服务端同样拒绝这种组合。
 * * 面板只做与 prepare_resume 对齐的前置提示（base 的 lint / 公开与隐藏仿真
 *   未在候选 RTL 上通过时不允许 verify / eda 入口），最终裁决仍在服务端。
 * * 需求与规格同样是继承来的：这里只展示、不可编辑，要改就走新建页的克隆入口，
 *   不提供第三条「就地改规格」的路径。
 */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { artifactText, type ApiClient } from "../api/client";
import type {
  EdaStageName,
  BundleSource,
  ResumeStage,
  RerunRequest,
  RTLInput,
  RunDetail,
  StageName,
  StageResult,
  TraceFormat,
  WorkflowOptions,
} from "../api/types";
import { errorMessage } from "../lib/errors";
import { useCapabilities } from "../hooks/useHealth";
import { isTerminal } from "../lib/honesty";
import {
  MAX_DEBUG_ATTEMPTS,
  MAX_FORMAL_TASKS,
  defaultParameters,
  registeredCapability,
  MAX_INLINE_RTL_BYTES,
  MAX_SOURCE_BYTES,
  MAX_BUNDLE_BYTES,
  initialForm,
  validateCapabilities,
  MAX_SEED,
  MAX_TIMEOUT_S,
  utf8ByteLength,
  buildCoveragePolicy,
  coverageDraft,
  validateCoveragePolicy,
  type CoveragePolicyDraft,
  buildMutationPolicy,
  mutationDraft,
  validateMutationPolicy,
  validateBundle,
  type MutationPolicyDraft,
} from "../lib/options";
import { CoveragePolicyFields } from "./CoveragePolicyFields";
import { MutationPolicyFields } from "./MutationPolicyFields";
import { BundleEditor } from "./BundleEditor";

type RTLMode = "inherit" | "edit" | "generate";

interface OptionDraft extends CoveragePolicyDraft, MutationPolicyDraft {
  seed: string;
  timeoutS: string;
  maxDebugAttempts: string;
  traceFormat: TraceFormat;
  assertions: boolean;
  coverage: boolean;
  synth: boolean;
  schematic: boolean;
  backend: boolean;
  pdkId: string;
  formalTasks: string[];
}

export interface RerunPanelProps {
  client: ApiClient;
  run: RunDetail;
  requestedFile?: string | null;
  requestedLine?: number | null;
  onSelectFile?: (path: string) => void;
}

const STAGE_HINT: Record<ResumeStage, string> = {
  design:
    "Runs design, lint, public and hidden simulation, then every enabled EDA stage.",
  verify:
    "Reuses the stored specification and RTL, then runs public and hidden simulation plus enabled EDA stages.",
  eda: "Reuses the stored simulation evidence and runs only the selected EDA stages.",
};

/** 与服务端 ``EDA_STAGES`` 同序：勾选顺序不影响执行顺序。 */
const EDA_ORDER: readonly EdaStageName[] = [
  "coverage",
  "mutation",
  "formal",
  "synth",
  "schematic",
  "backend",
];

/** 报告里同一阶段可能有多轮尝试，最后一条才是最终结论。 */
function lastStage(stages: readonly StageResult[], stage: StageName): StageResult | null {
  let found: StageResult | null = null;
  for (const item of stages) {
    if (item.stage === stage) {
      found = item;
    }
  }
  return found;
}

/** 服务端要求：该阶段 PASSED，且证据绑定在 base 的候选 RTL 上。 */
function passedOn(result: StageResult | null, checksum: string, bundleDigest?: string): boolean {
  return result !== null && result.status === "PASSED" && result.rtl_checksum === checksum
    && (bundleDigest === undefined || result.bundle_digest === bundleDigest);
}

function draftFrom(options: WorkflowOptions): OptionDraft {
  return {
    seed: String(options.seed),
    timeoutS: String(options.timeout_s),
    maxDebugAttempts: String(options.max_debug_attempts),
    traceFormat: options.trace_format,
    assertions: options.assertions,
    coverage: options.coverage,
    ...coverageDraft(options.coverage_policy),
    ...mutationDraft(options.mutation, options.mutation_policy),
    synth: options.synth,
    schematic: options.schematic,
    backend: options.backend,
    pdkId: options.pdk_id ?? "",
    formalTasks: [...options.formal_tasks],
  };
}

function parseInteger(raw: string, min: number, max: number): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    return null;
  }
  const value = Number.parseInt(trimmed, 10);
  return Number.isSafeInteger(value) && value >= min && value <= max ? value : null;
}

function validateDraft(draft: OptionDraft): string[] {
  const errors: string[] = [];
  if (parseInteger(draft.seed, 0, MAX_SEED) === null) {
    errors.push(`Seed must be an integer between 0 and ${MAX_SEED}.`);
  }
  const timeout = Number(draft.timeoutS.trim());
  if (!draft.timeoutS.trim() || !Number.isFinite(timeout) || timeout <= 0 || timeout > MAX_TIMEOUT_S) {
    errors.push(`Timeout must be greater than 0 and at most ${MAX_TIMEOUT_S} seconds.`);
  }
  if (parseInteger(draft.maxDebugAttempts, 0, MAX_DEBUG_ATTEMPTS) === null) {
    errors.push(`Debug attempts must be an integer between 0 and ${MAX_DEBUG_ATTEMPTS}.`);
  }
  if (draft.schematic && !draft.synth) {
    errors.push("Schematic requires synthesis: enable Synth first.");
  }
  if (draft.backend && !draft.synth) {
    errors.push("Backend requires synthesis: enable Synth first.");
  }
  if (draft.pdkId.trim() && !draft.synth) {
    errors.push("A PDK ID only applies when Synth is enabled.");
  }
  return errors;
}

/** 只在输入及登记任务校验通过后构造；规格与参数继续继承base。 */
function buildOptions(base: WorkflowOptions, draft: OptionDraft): WorkflowOptions {
  const pdkId = draft.pdkId.trim();
  return {
    ...base,
    seed: Number.parseInt(draft.seed.trim(), 10),
    timeout_s: Number(draft.timeoutS.trim()),
    max_debug_attempts: Number.parseInt(draft.maxDebugAttempts.trim(), 10),
    formal_tasks: draft.formalTasks,
    trace_format: draft.traceFormat,
    assertions: draft.assertions,
    coverage: draft.coverage,
    coverage_policy: draft.coverage ? buildCoveragePolicy(draft) : {
      mode: "report-only", thresholds: null, functional_required: false,
    },
    mutation: draft.mutation,
    mutation_policy: draft.mutation ? buildMutationPolicy(draft) : { mode: "report-only", minimum_score: null },
    synth: draft.synth,
    schematic: draft.schematic,
    backend: draft.backend,
    pdk_id: pdkId === "" ? null : pdkId,
  };
}

export function RerunPanel({ client, run, requestedFile, requestedLine, onSelectFile }: RerunPanelProps) {
  const navigate = useNavigate();
  const report = run.report;
  const capabilities = useCapabilities(client);
  const declared = capabilities.loading || capabilities.error ? null : capabilities.data;
  const registered = report ? registeredCapability(declared, report.design,
    report.verification_package ?? "legacy", report.parameters ?? defaultParameters(report.design)) : undefined;
  const baseOptions = report?.options ?? null;
  const baseRtl = report?.rtl ?? null;
  const baseChecksum = baseRtl?.checksum ?? null;
  const bundle = report?.rtl_bundle ?? null;

  const visibleOk = report !== null && baseChecksum !== null
    ? (bundle === null || !!bundle.digest) && passedOn(lastStage(report.stages, "visible"), baseChecksum, bundle?.digest)
    : false;
  const hiddenOk = report !== null && baseChecksum !== null
    ? (bundle === null || !!bundle.digest) && passedOn(lastStage(report.stages, "hidden"), baseChecksum, bundle?.digest)
    : false;
  const lintOk = report !== null && baseChecksum !== null
    ? (bundle === null || !!bundle.digest) && passedOn(lastStage(report.stages, "lint"), baseChecksum, bundle?.digest)
    : false;
  const simulationOk = visibleOk && hiddenOk;
  const simulationMismatch = report !== null && baseChecksum !== null && ["visible", "hidden"].some((name) => {
    const result = lastStage(report.stages, name as StageName);
    return result !== null && (result.rtl_checksum !== baseChecksum
      || bundle !== null && result.bundle_digest !== bundle.digest);
  });

  // 旧报告没有完整bundle身份时保留只读边界；新报告按显式清单编辑全部文件。
  const rtlFileNames = new Set<string>();
  if (report !== null) {
    if (report.rtl !== null) {
      rtlFileNames.add(report.rtl.name);
    }
    for (const item of report.stages) {
      for (const ref of item.artifacts) {
        if (ref.kind === "RTL") {
          rtlFileNames.add(ref.name);
        }
      }
    }
  }
  const multiFileRtl = rtlFileNames.size > 1;

  const [stage, setStage] = useState<ResumeStage>(simulationOk ? "verify" : "design");
  // null 表示“全部已启用阶段”；一旦手动勾选就变成显式集合（只能是子集）。
  const [edaSelection, setEdaSelection] = useState<EdaStageName[] | null>(null);
  const [rtlMode, setRtlMode] = useState<RTLMode>("inherit");
  const [rtlText, setRtlText] = useState("");
  const [bundleFiles, setBundleFiles] = useState<BundleSource[]>([]);
  const [entryFile, setEntryFile] = useState(bundle?.entry_file ?? "");
  const [includeDirs, setIncludeDirs] = useState<string[]>(bundle?.include_dirs ?? []);
  const [rtlBusy, setRtlBusy] = useState(false);
  const [rtlError, setRtlError] = useState<string | null>(null);
  const [draft, setDraft] = useState<OptionDraft | null>(
    baseOptions === null ? null : draftFrom(baseOptions),
  );
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadController = useRef<AbortController | null>(null);
  const submitController = useRef<AbortController | null>(null);
  useEffect(() => () => {
    loadController.current?.abort();
    submitController.current?.abort();
  }, [run.run_id]);

  if (report === null || baseOptions === null || draft === null) {
    return (
      <p className="muted">
        This run has no stored report, so there is no specification, RTL or option set to
        re-run from. Start a new run instead.
      </p>
    );
  }

  const resumable =
    report.specification !== null && baseRtl !== null && report.dependency_manifest !== null;

  const enabledEda = [
    draft.coverage ? "coverage" : null,
    draft.mutation ? "mutation" : null,
    draft.formalTasks.length > 0 ? "formal" : null,
    draft.synth ? "synth" : null,
    draft.schematic ? "schematic" : null,
    draft.backend ? "backend" : null,
  ].filter((name): name is EdaStageName => name !== null);

  // 选项里关掉的阶段不能留在选择里：否则会提交一个服务端必然拒绝的组合。
  const edaSelected =
    edaSelection === null
      ? enabledEda
      : edaSelection.filter((name) => enabledEda.includes(name));

  const toggleEda = (name: EdaStageName, checked: boolean) => {
    const current = new Set(edaSelected);
    if (checked) {
      current.add(name);
    } else {
      current.delete(name);
    }
    setEdaSelection(EDA_ORDER.filter((item) => current.has(item)));
  };

  // 与服务端 prepare_resume 的前置条件逐条对应；这里只提前说清楚，不代替它。
  let stageBlocker: string | null = null;
  if (!isTerminal(run.status)) {
    stageBlocker = "Wait until this run reaches a terminal status before re-running it.";
  } else if (!run.request) {
    stageBlocker = "No request is stored for this run, so the requirement cannot be inherited.";
  } else if (!resumable) {
    stageBlocker =
      "This run's report is missing the specification, RTL or dependency manifest, so it cannot be a base for a new run.";
  } else if ((stage === "eda" && !simulationOk) || (stage === "verify" && simulationMismatch)) {
    stageBlocker =
      "Public and hidden simulation did not pass on this RTL. Re-run from design so both stages actually run again.";
  } else if (stage === "verify" && !lintOk) {
    stageBlocker =
      "Lint did not pass on this RTL. Re-run from design so lint runs again.";
  } else if (stage === "eda" && bundle !== null && report.verification_identity?.environment_complete !== true) {
    stageBlocker = "The base execution environment is unknown. Use verify for fresh simulation; static declarations cannot establish reuse.";
  } else if (stage === "eda" && enabledEda.length === 0) {
    stageBlocker =
      "No EDA stage is enabled below. Enable coverage, mutation, formal, synth, schematic or backend, or use the verify entry.";
  } else if (stage === "eda" && edaSelected.length === 0) {
    stageBlocker = "Select at least one EDA stage to re-run below.";
  } else if (stage === "eda" && (Number(draft.seed) !== baseOptions.seed
    || Number(draft.timeoutS) !== baseOptions.timeout_s || draft.traceFormat !== baseOptions.trace_format
    || draft.assertions !== baseOptions.assertions)) {
    stageBlocker = "Simulation conditions changed. Use verify to rerun public and hidden simulation.";
  }

  const update = (patch: Partial<OptionDraft>) => {
    setDraft((current) => (current === null ? current : { ...current, ...patch }));
  };

  // 与新建页一致：关掉 synth 时一并清掉依赖它的选项，避免提交必然失败的组合。
  const toggleSynth = (checked: boolean) => {
    setDraft((current) =>
      current === null
        ? current
        : {
            ...current,
            synth: checked,
            schematic: checked ? current.schematic : false,
            backend: checked ? current.backend : false,
            pdkId: checked ? current.pdkId : "",
          },
    );
  };

  const startEditing = async () => {
    setRtlMode("edit");
    const artifact = baseRtl;
    if (artifact === null || (bundle !== null ? bundleFiles.length > 0 : rtlText !== "") || rtlBusy) {
      return;
    }
    const controller = new AbortController();
    loadController.current?.abort();
    loadController.current = controller;
    setRtlBusy(true);
    setRtlError(null);
    try {
      if (bundle !== null) {
        if (bundle.files.length > 32 || bundle.files.reduce((sum, item) => sum + item.artifact.size_bytes, 0) > MAX_BUNDLE_BYTES) {
          throw new Error("The archived bundle exceeds the supported input limits.");
        }
        const loaded: BundleSource[] = [];
        for (const item of bundle.files) {
          if (controller.signal.aborted) return;
          const file = await client.fetchArtifact(run.run_id, item.artifact, controller.signal);
          const text = await artifactText(file, item.artifact, MAX_SOURCE_BYTES, true);
          loaded.push({ path: item.path, role: item.role, text });
        }
        if (!controller.signal.aborted) setBundleFiles(loaded);
      } else {
        // 旧单文件客户端保留二参数调用；取消标记仍阻止迟到响应写入界面。
        const file = await client.fetchArtifact(run.run_id, artifact);
        const text = await artifactText(file, artifact, MAX_INLINE_RTL_BYTES);
        if (!controller.signal.aborted) setRtlText(text);
      }
    } catch (cause) {
      if (!controller.signal.aborted) setRtlError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted) setRtlBusy(false);
    }
  };

  const switchRtlMode = (mode: RTLMode) => {
    loadController.current?.abort();
    setRtlBusy(false);
    setRtlMode(mode);
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const errors = [...validateDraft(draft), ...validateCoveragePolicy(
      draft, draft.coverage, report.verification_package ?? "legacy",
    ), ...validateMutationPolicy(draft, report.verification_package ?? "legacy")];
    if (stageBlocker !== null || busy) return;
    if ((report.verification_package === "enhanced-v1" || bundle !== null)
        && (!registered || declared?.features.stage_resume !== true)) {
      errors.push("The inherited package/parameter identity and resume support must be declared by the server.");
    } else if (declared?.features.stage_resume === false) {
      errors.push("The server does not declare stage resume support.");
    }
    if (JSON.stringify(draft.formalTasks) !== JSON.stringify(baseOptions.formal_tasks)
        && declared?.features.formal_registered_tasks !== true) {
      errors.push("Changing formal tasks requires registered formal task support.");
    }
    if (draft.formalTasks.length > Math.min(MAX_FORMAL_TASKS, declared?.input_limits.formal_tasks ?? MAX_FORMAL_TASKS) || (registered && draft.formalTasks.some(
      (name) => !registered.formal_tasks.some((task) => task.name === name)))) errors.push("Formal tasks must be selected from this registered profile.");
    if (!registered && JSON.stringify(draft.formalTasks) !== JSON.stringify(baseOptions.formal_tasks)) {
      errors.push("Formal task declarations are unknown; inherited tasks cannot be changed.");
    }
    let rtl: RTLInput | null = null;
    if (stage === "design") {
      if (rtlMode === "edit" && bundle !== null) {
        errors.push(...validateBundle(bundleFiles, entryFile, includeDirs));
        if (bundleFiles.length === 0 || rtlBusy || rtlError !== null) errors.push("The complete bundle must load before editing can be submitted.");
        rtl = { kind: "bundle", top: bundle.top, entry_file: entryFile, files: bundleFiles,
          include_dirs: includeDirs, parameters: bundle.parameters };
      } else if (rtlMode === "edit") {
        const bytes = utf8ByteLength(rtlText);
        if (bytes === 0) {
          errors.push("Inline RTL is empty.");
        } else if (bytes > MAX_INLINE_RTL_BYTES) {
          errors.push(
            `Inline RTL is ${bytes} bytes; the limit is ${MAX_INLINE_RTL_BYTES} bytes (64 KiB).`,
          );
        } else {
          rtl = { kind: "inline", text: rtlText };
        }
      } else if (rtlMode === "generate") {
        rtl = { kind: "generate" };
      }
    }

    errors.push(...validateCapabilities({ ...initialForm(report.design), ...draft,
      verificationPackage: report.verification_package ?? "legacy",
      parameters: report.parameters ?? defaultParameters(report.design),
      rtlKind: rtl?.kind ?? (bundle ? "bundle" : "registered"), rtlText,
      bundleFiles: rtl?.kind === "bundle" ? rtl.files : [], entryFile, includeDirs,
    }, declared));
    if (errors.length > 0) {
      setError(errors.join(" "));
      return;
    }

    const controller = new AbortController();
    submitController.current = controller;
    setBusy(true);
    try {
      // 只有 eda 入口才携带收窄集合；其他入口附带 null 只会让载荷多出无意义字段。
      const payload: RerunRequest = {
        stage,
        rtl,
        options: buildOptions(baseOptions, draft),
      };
      if (stage === "eda") {
        payload.eda_stages = edaSelected;
      }
      const next = report.verification_package === "enhanced-v1" || bundle !== null
        ? await client.rerunRun(run.run_id, payload, controller.signal)
        : await client.rerunRun(run.run_id, payload);
      if (!controller.signal.aborted) navigate(`/runs/${next.run_id}`);
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  };

  return (
    <form className="stack" onSubmit={onSubmit}>
      <p className={capabilities.error ? "inline-error" : "muted"}>
        {capabilities.error ? errorMessage(capabilities.error) : capabilities.loading ? "Loading static API declarations…" :
          `API revision ${declared?.api_revision ?? "unknown"}; registered capabilities are not installed-tool evidence.`}
      </p>
      <p className="muted">
        Creates a new run that reuses the requirement and specification stored in this run.
        This run is never modified, and the new report is marked partial: it only contains
        the stages that actually ran here.
      </p>

      {/* 续跑不接受新的需求文本：想改措辞只能克隆配置另起一个 run。 */}
      <div className="field">
        <span>Inherited requirement (read-only)</span>
        <p className="muted mono">{run.request?.requirement ?? "—"}</p>
        <p className="muted">
          The requirement and specification cannot be edited here. To change the wording,
          clone this configuration into a new run and edit it on the new-run page.
        </p>
        <div className="row">
          <Link
            className="button"
            to={`/runs/new?from=${encodeURIComponent(run.run_id)}&design=${encodeURIComponent(run.design)}`}
          >
            Edit requirement and start a new run
          </Link>
        </div>
      </div>

      <label className="field">
        <span>Entry stage</span>
        <select value={stage} onChange={(event) => setStage(event.target.value as ResumeStage)}>
          <option value="design">design — re-run design, lint and simulation</option>
          <option value="verify">verify — reuse stored RTL, re-run simulation</option>
          <option value="eda">eda — reuse simulation evidence, re-run EDA stages</option>
        </select>
      </label>
      <p className="muted">{STAGE_HINT[stage]}</p>

      {stage === "design" ? (
        <>
          <div className="field">
            <span>RTL for this re-run</span>
            <div className="check-row">
              <label>
                <input
                  type="radio"
                  name="rerun-rtl-mode"
                  checked={rtlMode === "inherit"}
                  onChange={() => switchRtlMode("inherit")} 
                />
                reuse the stored RTL
              </label>
              <label>
                <input
                  type="radio"
                  name="rerun-rtl-mode"
                  checked={rtlMode === "edit"}
                  disabled={baseRtl === null || (multiFileRtl && bundle === null)}
                  onChange={startEditing}
                />
                edit RTL
              </label>
              <label>
                <input
                  type="radio"
                  name="rerun-rtl-mode"
                  checked={rtlMode === "generate"}
                  onChange={() => switchRtlMode("generate")} 
                />
                regenerate with the LLM
              </label>
            </div>
          </div>

          {rtlMode === "edit" && bundle !== null ? (
            <BundleEditor files={bundleFiles} entryFile={entryFile} includeDirs={includeDirs}
              requestedFile={requestedFile} requestedLine={requestedLine} onSelectFile={onSelectFile}
              disabled={rtlBusy || rtlError !== null || busy} onChange={(patch) => {
                if (patch.files !== undefined) setBundleFiles(patch.files);
                if (patch.entryFile !== undefined) setEntryFile(patch.entryFile);
                if (patch.includeDirs !== undefined) setIncludeDirs(patch.includeDirs);
              }} />
          ) : rtlMode === "edit" ? (
            <label className="field">
              <span>
                Inline RTL ({utf8ByteLength(rtlText)} / {MAX_INLINE_RTL_BYTES} bytes)
              </span>
              <textarea
                rows={18}
                className="mono"
                spellCheck={false}
                value={rtlText}
                disabled={rtlBusy}
                onChange={(event) => setRtlText(event.target.value)}
              />
            </label>
          ) : null}
          {bundle !== null ? <p className="muted">
            Every source/header, path, compilation-order or include change creates a new candidate and reruns lint and all simulation.
            Package and parameters remain inherited; changing specification semantics requires a new full run.
          </p> : multiFileRtl ? (
            <p className="verdict-warning">
              This run references more than one RTL file ({[...rtlFileNames].join(", ")}).
              Inline editing only covers the single RTL artifact this workflow stores; edit
              the sources outside the console and start a new run.
            </p>
          ) : (
            <p className="muted">
              Single file, up to {MAX_INLINE_RTL_BYTES} bytes (64 KiB); larger input is
              rejected by the server.
            </p>
          )}
          {rtlMode === "edit" && rtlBusy ? <p className="muted">Loading RTL…</p> : null}
          {rtlError ? <p className="inline-error">{rtlError}</p> : null}
          {rtlMode === "generate" ? (
            <p className="muted">
              Regeneration needs an LLM client configured on the server; if it is missing the
              request fails and nothing is invented.
            </p>
          ) : null}
        </>
      ) : (
        <p className="muted">
          RTL cannot be changed from this entry: lint must re-run whenever the RTL changes, so
          use the design entry for that.
        </p>
      )}

      <div className="row">
        <span className="badge badge-muted">base {report.run_id}</span>
        {baseChecksum ? <span className="muted mono">rtl {baseChecksum.slice(0, 12)}…</span> : null}
        {bundle !== null ? <span className="muted mono">bundle {bundle.digest ?? "unknown"} · {report.verification_package ?? "legacy"} · {JSON.stringify(bundle.parameters)}</span> : null}
        <span className="muted">
          seed {draft.seed} · timeout {draft.timeoutS}s · debug {draft.maxDebugAttempts} · trace{" "}
          {draft.traceFormat} · EDA {enabledEda.length > 0 ? enabledEda.join(", ") : "none"}
        </span>
        <span className="grow" />
        <button type="button" className="button" onClick={() => setAdvanced(!advanced)}>
          {advanced ? "Hide options" : "Show options"}
        </button>
      </div>

      {stage === "eda" && enabledEda.length > 0 ? (
        <div className="field">
          <span>EDA stages to re-run</span>
          <div className="check-row">
            {enabledEda.map((name) => (
              <label key={name}>
                <input
                  type="checkbox"
                  checked={edaSelected.includes(name)}
                  onChange={(event) => toggleEda(name, event.target.checked)}
                />
                {name}
              </label>
            ))}
          </div>
          <p className="muted">
            Only selected stages execute in the new report. Unselected stages are not_run here;
            their historical results remain in the base run. Reuse requires matching raw XML, execution,
            bundle, specification, verification dependencies and known actual environment.
          </p>
        </div>
      ) : null}

      {advanced ? (
        <>
          <div className="form-grid">
            <label className="field">
              <span>Seed</span>
              <input
                inputMode="numeric"
                value={draft.seed}
                disabled={stage === "eda"}
                onChange={(event) => update({ seed: event.target.value })}
              />
            </label>
            <label className="field">
              <span>Timeout (seconds, max {MAX_TIMEOUT_S})</span>
              <input
                inputMode="decimal"
                value={draft.timeoutS}
                disabled={stage === "eda"}
                onChange={(event) => update({ timeoutS: event.target.value })}
              />
            </label>
            <label className="field">
              <span>Max debug attempts (0-{MAX_DEBUG_ATTEMPTS})</span>
              <input
                inputMode="numeric"
                value={draft.maxDebugAttempts}
                onChange={(event) => update({ maxDebugAttempts: event.target.value })}
              />
            </label>
            <label className="field">
              <span>Trace format</span>
              <select
                value={draft.traceFormat}
                disabled={stage === "eda"}
                onChange={(event) =>
                  update({ traceFormat: event.target.value as TraceFormat })
                }
              >
                <option value="none">none</option>
                <option value="vcd">vcd</option>
                <option value="fst">fst</option>
              </select>
            </label>
          </div>

          <div className="check-row">
            <label>
              <input
                type="checkbox"
                checked={draft.assertions}
                disabled={stage === "eda"}
                onChange={(event) => update({ assertions: event.target.checked })}
              />
              assertions
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.coverage}
                onChange={(event) => update({ coverage: event.target.checked })}
              />
              coverage
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.synth}
                onChange={(event) => toggleSynth(event.target.checked)}
              />
              synth
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.schematic}
                disabled={!draft.synth}
                onChange={(event) => update({ schematic: event.target.checked })}
              />
              schematic
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.backend}
                disabled={!draft.synth}
                onChange={(event) => update({ backend: event.target.checked })}
              />
              backend (demo)
            </label>
          </div>

          {draft.coverage ? <CoveragePolicyFields draft={draft}
            enhanced={report.verification_package === "enhanced-v1"} onChange={update} /> : null}
          <MutationPolicyFields draft={draft} enhanced={report.verification_package === "enhanced-v1"} onChange={update} />

          <label className="field">
            <span>PDK ID (only with synth)</span>
            <input
              value={draft.pdkId}
              disabled={!draft.synth}
              onChange={(event) => update({ pdkId: event.target.value })}
              placeholder="e.g. sky130_demo"
            />
          </label>

          <div className="field">
            <span>Registered formal tasks</span>
            {registered ? <div className="check-row">{registered.formal_tasks.map((task) => (
              <label key={task.name}><input type="checkbox" checked={draft.formalTasks.includes(task.name)}
                disabled={!draft.formalTasks.includes(task.name) && draft.formalTasks.length >= Math.min(MAX_FORMAL_TASKS, declared?.input_limits.formal_tasks ?? MAX_FORMAL_TASKS)}
                onChange={(event) => update({ formalTasks: event.target.checked ? [...draft.formalTasks, task.name] : draft.formalTasks.filter((name) => name !== task.name) })} />
                {task.name} · {task.mode} · depth {task.depth}
              </label>
            ))}</div> : <p className="muted">Declarations unknown. Inherited tasks: {draft.formalTasks.join(", ") || "none"}.</p>}
            <p className="muted">Selections only schedule new execution; they do not inherit proof results. Specification/package/parameter changes require a new full run.</p>
          </div>
        </>
      ) : null}

      {stageBlocker ? <p className="inline-error">{stageBlocker}</p> : null}
      {error ? <p className="inline-error">{error}</p> : null}

      <div className="row">
        <button
          type="submit"
          className="button button-primary"
          disabled={busy || stageBlocker !== null}
        >
          {busy ? "Submitting…" : `Re-run from ${stage}`}
        </button>
        <span className="muted">
          The new run gets its own run id; this page keeps showing the original evidence.
        </span>
      </div>
    </form>
  );
}
