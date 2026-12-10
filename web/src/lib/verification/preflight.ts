/**
 * Verify 预检页的纯函数层：把「服务端已经给出的事实」整理成 Plan schema 2 完整输入。
 *
 * 为什么单独成文件：这几步是整条链路里最容易伪造的地方——资产清单来自 Revision 草稿，
 * 交付后端配方来自预检批准结果，两处都宁可少一条并在界面上说明，
 * 也不允许在前端补造一个 recipe / provider_id / checksum（红线 1、红线 8）。
 *
 * 所有函数都是纯的：不 fetch、不读环境变量、不依赖 React，便于直接单测。
 */
import type {
  IdePlanAsset,
  IdePlanAssets,
  IdePlanInputPin,
  IdeStageKind,
  IdeStageProvider,
  IdeVerificationPreview,
  IdeResourceRequest,
} from "../../api/ideVerification";

/** 草稿资产的角色词表（`DesignAssetIdentity`），与 Plan 的 `AssetRole` 不是同一套拼写。 */
const DRAFT_ROLE_TO_PLAN: Record<string, IdePlanAsset["role"]> = {
  testbench: "testbench",
  reference_model: "reference_model",
  assertion: "assertions",
  constraint: "constraints",
  verification_config: "support",
};

/** Plan 允许登记交付后端的阶段：与服务端 ``PLAN_STAGE_KINDS`` 同源，多出来的属于编排。 */
const PLAN_PROVIDER_STAGES: readonly IdeStageKind[] = [
  "lint",
  "simulation",
  "formal",
  "coverage",
  "mutation",
  "synthesis",
  "netlist",
];

/** 与后端 ``RECIPE_PATTERN`` 一致：宁可本地先拒，也不让 422 变成用户看不懂的报错。 */
const RECIPE_PATTERN = /^[a-z][a-z0-9._+-]{0,63}$/;

const PATH_LIMIT = 240;
const CHECKSUM_PATTERN = /^sha256:[0-9a-f]{64}$/;
/** 单文件字节上限与服务端 ``MAX_ASSET_BYTES`` 对齐（16 MiB）。 */
const MAX_ASSET_BYTES = 16 * 1024 * 1024;
const MAX_ASSET_FILES = 64;

export interface AssetMapping {
  assets: IdePlanAssets | null;
  /** 因为角色不认识、字段缺失或超额而被丢弃的条目数；界面必须把它说出来。 */
  skipped: number;
  hasTestbench: boolean;
  error: string | null;
}

/**
 * 把 Revision 源码草稿的验证资产映射成 Plan 资产清单。
 *
 * 入参刻意是 `readonly unknown[]`：`ideDesigns.ts` 把 `source.assets` 记成 `unknown[]`
 * （RTL 画布不解释它），这里只做「能认出多少算多少」的白名单解析，
 * 认不出的条目计入 `skipped` 而不是猜一个角色。
 */
export function mapDraftAssets(
  raw: readonly unknown[],
  options: { entryFile?: string | null; expectedTests: number; notes?: string } = { expectedTests: 1 },
): AssetMapping {
  const files: IdePlanAsset[] = [];
  const seen = new Set<string>();
  let skipped = 0;
  (raw ?? []).forEach((item) => {
    if (files.length >= MAX_ASSET_FILES) {
      skipped += 1;
      return;
    }
    if (item === null || typeof item !== "object") {
      skipped += 1;
      return;
    }
    const entry = item as Record<string, unknown>;
    const path = typeof entry.path === "string" ? entry.path.trim() : "";
    const role = typeof entry.role === "string" ? DRAFT_ROLE_TO_PLAN[entry.role] : undefined;
    const checksum = typeof entry.checksum === "string" ? entry.checksum : "";
    const size = typeof entry.size_bytes === "number" ? entry.size_bytes : NaN;
    const key = path.toLowerCase();
    if (!path || path.length > PATH_LIMIT || !role || !CHECKSUM_PATTERN.test(checksum)
      || !Number.isInteger(size) || size < 1 || size > MAX_ASSET_BYTES || seen.has(key)) {
      // 角色不认识（例如未来新增的 draft 资产种类）或身份不完整：跳过，不补造。
      skipped += 1;
      return;
    }
    seen.add(key);
    files.push({ path, role, checksum, size_bytes: size });
  });
  if (!files.length) {
    return {
      assets: null,
      skipped,
      hasTestbench: false,
      error: raw.length
        ? "None of the draft assets carry a role/checksum the plan input accepts."
        : "The selected revision records no verification assets, so a plan input cannot be pinned.",
    };
  }
  const hasTestbench = files.some((file) => file.role === "testbench");
  const entryFile = options.entryFile ?? null;
  if (entryFile && !files.some((file) => file.path === entryFile)) {
    return { assets: null, skipped, hasTestbench, error: "entry_file must point at a listed asset." };
  }
  const expectedTests = options.expectedTests;
  if (!Number.isInteger(expectedTests) || expectedTests < 1 || expectedTests > 512) {
    return { assets: null, skipped, hasTestbench, error: "expected_tests must be an integer between 1 and 512." };
  }
  return {
    assets: {
      // 服务端按 path 大小写无关排序，前端先排一次，避免同一清单换个顺序就多一个版本。
      files: [...files].sort((a, b) => a.path.toLowerCase().localeCompare(b.path.toLowerCase())),
      expected_tests: expectedTests,
      entry_file: entryFile,
      notes: options.notes ?? "",
    },
    skipped,
    hasTestbench,
    error: hasTestbench ? null : "A verification package needs at least one testbench file.",
  };
}

export interface ProviderMapping {
  providers: IdeStageProvider[];
  /** simulation 缺席时，完整输入不能登记（判定门槛必须落在真实仿真证据上）。 */
  hasSimulation: boolean;
  dropped: { stage: string; reason: string }[];
}

/**
 * 交付后端一律取自预检批准结果：预检说这个 stage 用哪个 recipe/backend，
 * 前端才敢把它钉进完整输入；预检没给的阶段一个都不补。
 */
export function providersFromPreview(preview: IdeVerificationPreview | null): ProviderMapping {
  const providers: IdeStageProvider[] = [];
  const dropped: ProviderMapping["dropped"] = [];
  const seen = new Set<string>();
  (preview?.stages ?? []).forEach((stage) => {
    const kind = stage.stage as IdeStageKind;
    if (!PLAN_PROVIDER_STAGES.includes(kind)) {
      dropped.push({ stage: stage.stage, reason: "the plan accepts delivery backends for lint/simulation/formal/coverage/mutation/synthesis/netlist only" });
      return;
    }
    if (seen.has(kind)) {
      dropped.push({ stage: stage.stage, reason: "only one delivery backend per stage can be pinned" });
      return;
    }
    if (!RECIPE_PATTERN.test(stage.recipe)) {
      dropped.push({ stage: stage.stage, reason: "the preflight returned no usable recipe name" });
      return;
    }
    if (stage.backend === "provider" && !stage.provider_id) {
      dropped.push({ stage: stage.stage, reason: "a provider-backed stage must name its provider id" });
      return;
    }
    if (stage.state === "not_installed" || stage.state === "license_unavailable" || stage.state === "unsupported") {
      // 环境不具备的阶段照样可以钉住配方（P4 才有真实执行），但要在界面上说明它现在跑不了。
      dropped.push({ stage: stage.stage, reason: `the preflight marked this stage ${stage.state}` });
    }
    seen.add(kind);
    providers.push({
      stage: kind,
      backend: stage.backend,
      provider_id: stage.backend === "provider" ? stage.provider_id : null,
      recipe: stage.recipe,
      max_attempts: Math.max(1, Math.min(5, Math.trunc(stage.max_attempts || 1))),
    });
  });
  return { providers, hasSimulation: providers.some((entry) => entry.stage === "simulation"), dropped };
}

export interface PinDraftInput {
  revisionId: string;
  workflowVersionId: string | null;
  profileVersionId: string | null;
  topModule: string | null;
  resources: IdeResourceRequest;
  acceptClamp: boolean;
  seed: number | null;
  repeats: number;
  providers: IdeStageProvider[];
  assets: IdePlanAssets | null;
  notes: string;
  agentEnabled: boolean;
  maxGenerations: number;
  maxIterations: number;
  llmCallsBudget: number;
}

export interface PinDraft {
  pin: IdePlanInputPin | null;
  /** 还缺什么；界面逐条列出，而不是让按钮悄悄失效。 */
  missing: string[];
}

/** 组一份 schema 2 完整输入草稿；任何一项不合法都只报 missing，不发请求。 */
export function buildPinDraft(input: PinDraftInput): PinDraft {
  const missing: string[] = [];
  if (!/^[0-9a-f]{32}$/.test(input.revisionId)) {
    missing.push("A committed design revision must be selected.");
  }
  if (!input.assets) {
    missing.push("Verification assets could not be read from the selected revision.");
  }
  if (!input.providers.some((entry) => entry.stage === "simulation")) {
    missing.push("The simulation stage needs a delivery backend before an input can be pinned.");
  }
  if (!Number.isInteger(input.repeats) || input.repeats < 1 || input.repeats > 10) {
    missing.push("repeats must be an integer between 1 and 10.");
  }
  (["cpus", "memory_mib", "timeout_s"] as const).forEach((field) => {
    const value = input.resources[field];
    if (!Number.isInteger(value) || value < 1) {
      missing.push(`resources.${field} must be a positive integer.`);
    }
  });
  if (input.seed !== null && (!Number.isInteger(input.seed) || input.seed < 0 || input.seed > 2 ** 31 - 1)) {
    missing.push("seed must be an integer between 0 and 2147483647.");
  }
  if (input.agentEnabled && input.seed === null) {
    missing.push("Enabling agent repair requires a fixed seed so replays stay reproducible.");
  }
  if (input.notes.length > 500) {
    missing.push("notes must stay under 500 characters.");
  }
  if (missing.length) {
    return { pin: null, missing };
  }
  return {
    pin: {
      schema: 2,
      revision_id: input.revisionId,
      workflow_version_id: input.workflowVersionId,
      simulator_profile_version_id: input.profileVersionId,
      top_module: input.topModule,
      resources: { ...input.resources },
      accept_clamp: input.acceptClamp,
      seed: input.seed,
      repeats: input.repeats,
      providers: [...input.providers],
      assets: input.assets as IdePlanAssets,
      agent: {
        enabled: input.agentEnabled,
        max_generations: Math.trunc(input.maxGenerations),
        max_iterations: Math.trunc(input.maxIterations),
        llm_calls_budget: Math.trunc(input.llmCallsBudget),
        model_ref: null,
      },
      notes: input.notes,
    },
    missing,
  };
}

/** 资源差异表：requested / approved 逐字段并列，clamp 说明是谁裁的。 */
export function resourceRows(
  requested: IdeResourceRequest | null,
  approved: IdeResourceRequest | null,
  clamped: { field: string; requested: number; approved: number; source: string }[] = [],
): { field: keyof IdeResourceRequest; requested: number | null; approved: number | null; source: string | null }[] {
  const sourceByField = new Map(clamped.map((entry) => [entry.field, entry.source]));
  return (["cpus", "memory_mib", "timeout_s"] as const).map((field) => ({
    field,
    requested: requested ? requested[field] : null,
    approved: approved ? approved[field] : null,
    source: sourceByField.get(field) ?? null,
  }));
}

/** 预检的 `revision_id` 用空串表示「旧 Plan 无从确定」，界面不能把它显示成合法 id。 */
export function describeRevision(revisionId: string): string {
  return /^[0-9a-f]{32}$/.test(revisionId) ? revisionId : "not fixed by this plan";
}
