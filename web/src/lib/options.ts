/**
 * 提交表单的状态、校验与请求构造。
 *
 * 校验规则逐条复刻服务端 ``V2RunRequest`` / ``WorkflowOptionsV2``：客户端先拦一道
 * 只是为了少一次 422，服务端仍然是唯一可信边界。
 */
import type { CapabilitiesView, RegisteredProfileCapability, BundleSource, CoveragePolicy, MutationPolicy, DesignSpec, DesignId, DesignView, ResourceProfile, RTLInput, RunRequest, TraceFormat, VerificationPackage } from "../api/types";

export const MAX_INLINE_RTL_BYTES = 64 * 1024;
export const REQUIREMENT_MIN_CHARS = 8;
export const REQUIREMENT_MAX_CHARS = 4000;
export const MAX_FORMAL_TASKS = 12;
export const MAX_BUNDLE_FILES = 32;
export const MAX_SOURCE_BYTES = 1024 * 1024;
export const MAX_BUNDLE_BYTES = 8 * 1024 * 1024;

export function registeredCapability(capabilities: CapabilitiesView | null | undefined, design: DesignId | "",
                                     verificationPackage: VerificationPackage, parameters: Record<string, number>): RegisteredProfileCapability | undefined {
  return capabilities?.profiles.find((profile) => profile.design === design
    && profile.verification_package === verificationPackage
    && Object.keys(profile.parameters).length === Object.keys(parameters).length
    && Object.entries(parameters).every(([key, value]) => profile.parameters[key] === value));
}

export function validateCapabilities(form: RunFormState, capabilities: CapabilitiesView | null): string[] {
  const features: string[] = [];
  if (form.verificationPackage !== "legacy") features.push("verification_packages", "scene_matrix");
  if (form.rtlKind === "bundle") features.push("rtl_bundle");
  if (form.specSource === "structured") features.push("structured_specification");
  if (form.mutation) features.push("mutation");
  if (form.resourceProfile) features.push("resource_profiles");
  if (form.formalTasks.length > 0 && (form.verificationPackage !== "legacy" || form.rtlKind === "bundle")) features.push("formal_registered_tasks");
  if (form.coverage && (form.coverageMode === "required" || form.functionalRequired)) features.push("coverage_quality");
  if (!capabilities) return features.length === 0 ? []
    : ["Capability support is unknown. Upgrade the backend or wait for declarations before using enhanced features."];
  const errors = features.filter((name) => capabilities.features[name] !== true).map((name) => `The server does not declare ${name} support.`);
  const profile = registeredCapability(capabilities, form.design, form.verificationPackage, form.parameters);
  if (!profile) errors.push("This package and parameter combination is not declared by the server.");
  if (form.formalTasks.length > capabilities.input_limits.formal_tasks) errors.push("Formal task selection exceeds the server limit.");
  if (profile && form.formalTasks.some((name) => !profile.formal_tasks.some((task) => task.name === name))) {
    errors.push("Formal tasks must belong to the declared package and parameter identity.");
  }
  if (form.rtlKind === "inline" && utf8ByteLength(form.rtlText) > capabilities.input_limits.inline_rtl_bytes) {
    errors.push("Inline RTL exceeds the byte limit declared by this server.");
  }
  if (form.rtlKind === "bundle" && (form.bundleFiles.length > capabilities.input_limits.bundle_files
      || form.bundleFiles.some((item) => utf8ByteLength(item.text) > capabilities.input_limits.source_bytes)
      || form.bundleFiles.reduce((total, item) => total + utf8ByteLength(item.text), 0) > capabilities.input_limits.bundle_bytes)) {
    errors.push("The bundle exceeds the limits declared by this server.");
  }
  return errors;
}

export function defaultParameters(design: DesignId | ""): Record<string, number> {
  if (design === "fifo" || design === "async_fifo") return { DATA_WIDTH: 8, DEPTH: 16 };
  if (design === "uart") return { BIT_CYCLES: 868 };
  return {};
}
export const MAX_TIMEOUT_S = 7200;
export const MAX_SEED = 2_147_483_647;
export const MAX_DEBUG_ATTEMPTS = 5;
export const PDK_ID_PATTERN = /^[A-Za-z_][A-Za-z0-9_.-]*$/;

/**
 * 设计 id 的运行时白名单。``DesignId`` 是类型、URL 参数是字符串，
 * 用 ``Record<DesignId, true>`` 保证新增设计漏写时编译直接报错。
 */
const DESIGN_REGISTRY: Record<DesignId, true> = {
  fifo: true,
  async_fifo: true,
  apb: true,
  uart: true,
  spi: true,
  axi_lite: true,
};

/** ``?design=`` 只在确实是已知设计 id 时才采用，未知值一律丢弃。 */
export function isDesignId(value: string): value is DesignId {
  return Object.prototype.hasOwnProperty.call(DESIGN_REGISTRY, value);
}

export interface CoveragePolicyDraft {
  coverageMode: "report-only" | "required";
  coverageLineMin: string;
  coverageToggleMin: string;
  functionalRequired: boolean;
}

export function coverageDraft(policy?: CoveragePolicy): CoveragePolicyDraft {
  return { coverageMode: policy?.mode ?? "report-only",
    coverageLineMin: policy?.thresholds?.line_min == null ? "" : String(policy.thresholds.line_min),
    coverageToggleMin: policy?.thresholds?.toggle_min == null ? "" : String(policy.thresholds.toggle_min),
    functionalRequired: policy?.functional_required ?? false };
}

export function validateCoveragePolicy(draft: CoveragePolicyDraft, enabled: boolean,
                                       verificationPackage: VerificationPackage): string[] {
  if (!enabled) return [];
  const errors: string[] = [];
  const fields: [string, string][] = [["Line", draft.coverageLineMin], ["Toggle", draft.coverageToggleMin]];
  for (const [name, raw] of fields) {
    if (raw.trim() !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0 || Number(raw) > 100)) {
      errors.push(`${name} minimum must be a percentage between 0 and 100.`);
    }
  }
  if (draft.coverageMode === "required" && draft.coverageLineMin.trim() === ""
      && draft.coverageToggleMin.trim() === "" && !draft.functionalRequired) {
    errors.push("Required coverage needs an explicit line/toggle minimum or all mandatory functional bins.");
  }
  if (draft.functionalRequired && verificationPackage === "legacy") {
    errors.push("Mandatory functional bins are only registered for enhanced-v1.");
  }
  return errors;
}

export function buildCoveragePolicy(draft: CoveragePolicyDraft): CoveragePolicy {
  const line = draft.coverageLineMin.trim();
  const toggle = draft.coverageToggleMin.trim();
  return { mode: draft.coverageMode, functional_required: draft.functionalRequired,
    thresholds: line === "" && toggle === "" ? null : {
      line_min: line === "" ? null : Number(line), toggle_min: toggle === "" ? null : Number(toggle),
    } };
}

export interface MutationPolicyDraft {
  mutation: boolean;
  mutationMode: "report-only" | "required";
  mutationMinimum: string;
}

export function mutationDraft(enabled = false, policy?: MutationPolicy): MutationPolicyDraft {
  return { mutation: enabled, mutationMode: policy?.mode ?? "report-only",
    mutationMinimum: policy?.minimum_score == null ? "" : String(policy.minimum_score) };
}

export function validateMutationPolicy(draft: MutationPolicyDraft, pkg: VerificationPackage): string[] {
  if (!draft.mutation) return [];
  const errors: string[] = [];
  if (pkg !== "enhanced-v1") errors.push("Independent mutation requires enhanced-v1.");
  const raw = draft.mutationMinimum.trim();
  if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0 || Number(raw) > 100)) {
    errors.push("Mutation minimum must be a percentage between 0 and 100.");
  }
  if (draft.mutationMode === "required" && raw === "") {
    errors.push("Required mutation needs an explicit minimum; no baseline is assumed.");
  }
  return errors;
}

export function buildMutationPolicy(draft: MutationPolicyDraft): MutationPolicy {
  return { mode: draft.mutationMode,
    minimum_score: draft.mutationMinimum.trim() === "" ? null : Number(draft.mutationMinimum) };
}

export interface RunFormState extends CoveragePolicyDraft, MutationPolicyDraft {
  design: DesignId | "";
  requirement: string;
  rtlKind: RTLInput["kind"];
  rtlText: string;
  specSource: "registered" | "llm" | "structured";
  specificationText: string;
  verificationPackage: VerificationPackage;
  parameters: Record<string, number>;
  bundleFiles: BundleSource[];
  entryFile: string;
  includeDirs: string[];
  llmMode: "" | "live" | "record" | "replay";
  resourceProfile: "" | ResourceProfile;
  seed: string;
  timeoutS: string;
  maxDebugAttempts: string;
  traceFormat: TraceFormat;
  assertions: boolean;
  coverage: boolean;
  formalTasks: string[];
  synth: boolean;
  schematic: boolean;
  backend: boolean;
  pdkId: string;
}

export function initialForm(design: DesignId | "" = "fifo"): RunFormState {
  return {
    design,
    requirement: "",
    rtlKind: "registered",
    rtlText: "",
    specSource: "registered",
    specificationText: "",
    verificationPackage: "legacy",
    parameters: defaultParameters(design),
    bundleFiles: [],
    entryFile: `${design || "fifo"}.sv`,
    includeDirs: ["."],
    llmMode: "",
    resourceProfile: "",
    seed: "20261112",
    timeoutS: "1800",
    maxDebugAttempts: "2",
    traceFormat: "none",
    assertions: false,
    coverage: false,
    ...coverageDraft(),
    ...mutationDraft(),
    formalTasks: [],
    synth: false,
    schematic: false,
    backend: false,
    pdkId: "",
  };
}

/**
 * 把已存档的请求还原成表单状态：用于「Clone configuration」。
 *
 * 只还原请求里真实存在的字段，未提供的（例如历史记录缺 request）由调用方先判断；
 * inline RTL 原文随请求一起回填，其余所有开关保持与当次运行一致。
 */
export function formFromRequest(request: RunRequest): RunFormState {
  const base = initialForm(request.design);
  const rtl: RTLInput = request.rtl ?? { kind: "registered" };
  const options = request.options ?? null;
  const metadata = {
    resourceProfile: (request.resource_profile ?? "") as RunFormState["resourceProfile"],
    verificationPackage: request.verification_package ?? "legacy" as VerificationPackage,
    parameters: request.parameters ?? defaultParameters(request.design),
    specificationText: request.specification ? JSON.stringify(request.specification, null, 2) : "",
    bundleFiles: rtl.kind === "bundle" ? rtl.files.map((file) => ({ ...file })) : [],
    entryFile: rtl.kind === "bundle" ? rtl.entry_file : base.entryFile,
    includeDirs: rtl.kind === "bundle" ? [...rtl.include_dirs] : ["."],
  };
  if (options === null) {
    // 续跑请求不带 options：表单先填服务端默认值，由上层 rerun 覆盖。
    return {
      ...base,
      ...metadata,
      requirement: request.requirement,
      rtlKind: rtl.kind,
      rtlText: rtl.kind === "inline" ? rtl.text : "",
      specSource: request.spec_source,
      llmMode: request.llm_mode ?? "",
    };
  }
  return {
    ...base,
    ...metadata,
    design: request.design,
    requirement: request.requirement,
    rtlKind: rtl.kind,
    rtlText: rtl.kind === "inline" ? rtl.text : "",
    specSource: request.spec_source,
    llmMode: request.llm_mode ?? "",
    seed: String(options.seed),
    timeoutS: String(options.timeout_s),
    maxDebugAttempts: String(options.max_debug_attempts),
    traceFormat: options.trace_format,
    assertions: options.assertions,
    coverage: options.coverage,
    ...coverageDraft(options.coverage_policy),
    ...mutationDraft(options.mutation, options.mutation_policy),
    formalTasks: [...options.formal_tasks],
    synth: options.synth,
    schematic: options.schematic,
    backend: options.backend,
    pdkId: options.pdk_id ?? "",
  };
}

/** 服务端按 UTF-8 字节数限制 inline RTL，这里用同一个口径计数。 */
export function utf8ByteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

function integerInRange(
  raw: string,
  min: number,
  max: number,
  message: string,
  errors: string[],
): number {
  const trimmed = raw.trim();
  if (!/^-?\d+$/.test(trimmed)) {
    errors.push(message);
    return min;
  }
  const value = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(value) || value < min || value > max) {
    errors.push(message);
    return min;
  }
  return value;
}

function floatInRange(raw: string, min: number, max: number, message: string, errors: string[]): number {
  const trimmed = raw.trim();
  const value = Number(trimmed);
  if (!trimmed || !Number.isFinite(value) || value <= min || value > max) {
    errors.push(message);
    return min;
  }
  return value;
}

export function validateBundle(files: BundleSource[], entry: string, includes: string[]): string[] {
  const errors: string[] = [];
  const safe = (path: string, directory = false) =>
    directory && path === "." || (path.length > 0 && path.length <= 240 && /^[A-Za-z0-9_./-]+$/.test(path)
      && path.split("/").every((part) => part !== "" && part !== "." && part !== ".."
        && !part.startsWith("-") && !part.endsWith(".")
        && !/^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?$/i.test(part)));
  if (files.length === 0 || files.length > MAX_BUNDLE_FILES) errors.push("The bundle must contain 1–32 files.");
  if (new Set(files.map((file) => file.path.toLowerCase())).size !== files.length) errors.push("File paths are duplicated or collide by case.");
  let total = 0;
  const nodes = new Map<string, string>();
  for (const file of files) {
    const parts = file.path.split("/");
    for (let count = 1; count <= parts.length; count++) {
      const node = parts.slice(0, count).join("/");
      const previous = nodes.get(node.toLowerCase());
      if (previous !== undefined && previous !== node) errors.push(`Bundle directory case collision: ${node}`);
      nodes.set(node.toLowerCase(), node);
    }
    if (!safe(file.path)) errors.push(`Unsafe bundle path: ${file.path}`);
    if (!(file.role === "source" ? /\.(sv|v)$/ : /\.(svh|vh)$/).test(file.path)) errors.push(`File extension does not match its role: ${file.path}`);
    if (files.some((other) => other.path.toLowerCase().startsWith(file.path.toLowerCase() + "/"))) errors.push(`File/directory collision: ${file.path}`);
    const bytes = utf8ByteLength(file.text);
    total += bytes;
    if (bytes === 0 || bytes > MAX_SOURCE_BYTES) errors.push(`${file.path} must be nonempty and at most 1 MiB of UTF-8 bytes.`);
  }
  if (total > MAX_BUNDLE_BYTES) errors.push("The bundle exceeds 8 MiB of UTF-8 bytes.");
  if (!files.some((file) => file.role === "source" && file.path === entry)) errors.push("The entry must belong to the source list.");
  if (includes.length > MAX_BUNDLE_FILES || new Set(includes.map((path) => path.toLowerCase())).size !== includes.length) errors.push("Include directories are duplicated or exceed 32 entries.");
  for (const path of includes) {
    if (!safe(path, true) || path !== "." && !files.some((file) => file.path.startsWith(path + "/"))) errors.push(`Include directory does not belong to the bundle: ${path}`);
  }
  return errors;
}

export function validateForm(form: RunFormState, design: DesignView | undefined): string[] {
  const errors: string[] = [];

  if (!form.design) {
    errors.push("Select a design.");
  }

  const requirement = form.requirement.trim();
  if (requirement.length < REQUIREMENT_MIN_CHARS) {
    errors.push("Requirement must be at least 8 characters after trimming spaces.");
  } else if (featureLength(form.requirement) > REQUIREMENT_MAX_CHARS) {
    errors.push("Requirement must be 4000 characters or fewer.");
  }

  if (form.rtlKind === "inline") {
    const bytes = utf8ByteLength(form.rtlText);
    if (bytes === 0) {
      errors.push("Inline RTL is empty.");
    } else if (bytes > MAX_INLINE_RTL_BYTES) {
      errors.push(`Inline RTL is ${bytes} bytes; the limit is ${MAX_INLINE_RTL_BYTES} bytes (64 KiB).`);
    }
  }

  if (form.rtlKind === "bundle") errors.push(...validateBundle(form.bundleFiles, form.entryFile, form.includeDirs));
  if (Object.values(form.parameters).some((value) => !Number.isSafeInteger(value))) errors.push("Parameters must be registered integers.");
  if (form.specSource === "structured") {
    try {
      const spec = JSON.parse(form.specificationText) as DesignSpec;
      if (!spec || spec.design !== form.design || !Array.isArray(spec.ports)
          || !Array.isArray(spec.functional_requirements) || !Array.isArray(spec.corner_cases)) {
        errors.push("Structured specification must contain the selected design, ports, functional_requirements and corner_cases.")
      }
    } catch { errors.push("Structured specification is not valid JSON."); }
  }

  errors.push(...validateCoveragePolicy(form, form.coverage, form.verificationPackage));
  errors.push(...validateMutationPolicy(form, form.verificationPackage));

  if (form.schematic && !form.synth) {
    errors.push("Schematic requires synthesis: enable Synth first.");
  }
  if (form.backend && !form.synth) {
    errors.push("Backend requires synthesis: enable Synth first.");
  }

  const pdkId = form.pdkId.trim();
  if (form.backend && !pdkId) {
    errors.push("Backend requires a PDK ID.");
  }
  if (pdkId && !form.synth) {
    errors.push("A PDK ID only applies when Synth is enabled.");
  }
  if (pdkId && !PDK_ID_PATTERN.test(pdkId)) {
    errors.push(
      "PDK ID must be a server-registered identifier: letters, digits, '_', '.', '-' (not starting with a symbol).",
    );
  }

  if (form.formalTasks.length > MAX_FORMAL_TASKS) {
    errors.push(`Select at most ${MAX_FORMAL_TASKS} formal tasks.`);
  }
  if (design) {
    const registered = new Set(design.formal_tasks.map((task) => task.name));
    for (const task of form.formalTasks) {
      if (!registered.has(task)) {
        errors.push(`Formal task "${task}" is not registered for ${design.design}.`);
      }
    }
  }

  integerInRange(
    form.seed,
    0,
    MAX_SEED,
    `Seed must be an integer between 0 and ${MAX_SEED}.`,
    errors,
  );
  floatInRange(
    form.timeoutS,
    0,
    MAX_TIMEOUT_S,
    `Timeout must be greater than 0 and at most ${MAX_TIMEOUT_S} seconds.`,
    errors,
  );
  integerInRange(
    form.maxDebugAttempts,
    0,
    MAX_DEBUG_ATTEMPTS,
    `Debug attempts must be an integer between 0 and ${MAX_DEBUG_ATTEMPTS}.`,
    errors,
  );

  return errors;
}

function featureLength(value: string): number {
  // 服务端 len() 按码点数计；JS 的 length 按 UTF-16 单元计，用扩展运算符对齐。
  return [...value].length;
}

/** 只在 ``validateForm`` 返回空数组时调用。 */
export function buildRequest(form: RunFormState): RunRequest {
  const rtl: RTLInput =
    form.rtlKind === "bundle"
      ? { kind: "bundle", top: form.design, entry_file: form.entryFile,
          files: form.bundleFiles, include_dirs: form.includeDirs, parameters: form.parameters }
      : form.rtlKind === "inline"
      ? { kind: "inline", text: form.rtlText }
      : form.rtlKind === "generate"
        ? { kind: "generate" }
        : { kind: "registered" };

  const pdkId = form.pdkId.trim();

  return {
    design: form.design as DesignId,
    requirement: form.requirement,
    rtl,
    spec_source: form.specSource,
    ...(form.verificationPackage !== "legacy" || form.rtlKind === "bundle" || form.specSource === "structured"
      ? { verification_package: form.verificationPackage, parameters: form.parameters } : {}),
    ...(form.specSource === "structured" ? { specification: JSON.parse(form.specificationText) as DesignSpec } : {}),
    llm_mode: form.llmMode === "" ? null : form.llmMode,
    ...(form.resourceProfile ? { resource_profile: form.resourceProfile } : {}),
    options: {
      seed: Number.parseInt(form.seed.trim(), 10),
      timeout_s: Number(form.timeoutS.trim()),
      max_debug_attempts: Number.parseInt(form.maxDebugAttempts.trim(), 10),
      trace_format: form.traceFormat,
      assertions: form.assertions,
      coverage: form.coverage,
      ...(form.coverage ? { coverage_policy: buildCoveragePolicy(form) } : {}),
      ...(form.mutation ? { mutation: true, mutation_policy: buildMutationPolicy(form) } : {}),
      formal_tasks: [...form.formalTasks],
      synth: form.synth,
      schematic: form.schematic,
      backend: form.backend,
      pdk_id: pdkId === "" ? null : pdkId,
    },
  };
}

/** 新控制台共享的注册需求占位：不改变旧 API 的必填规则或 Golden 语义。 */
export function consoleForm(form: RunFormState): RunFormState {
  if (form.requirement.trim() || form.specSource !== "registered" || form.rtlKind === "generate") return form;
  return { ...form, requirement: `Verify the registered ${form.design} specification.` };
}

/** 与服务端 ``required_stages()`` 一致的阶段清单，用于提交前预览。 */
export function requestedStages(form: RunFormState): string[] {
  const stages = ["spec", "design", "lint", "visible", "hidden"];
  if (form.coverage) {
    stages.push("coverage");
  }
  if (form.mutation) stages.push(form.mutationMode === "required" ? "mutation (required)" : "mutation (report-only)");
  if (form.formalTasks.length > 0) {
    stages.push("formal");
  }
  if (form.synth) {
    stages.push("synth");
  }
  if (form.schematic) {
    stages.push("schematic");
  }
  if (form.backend) {
    stages.push("backend");
  }
  return stages;
}
