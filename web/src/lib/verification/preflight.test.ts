import { expect, it } from "vitest";

import type { IdeStageCapability, IdeVerificationPreview } from "../../api/ideVerification";
import {
  buildPinDraft,
  describeRevision,
  mapDraftAssets,
  providersFromPreview,
  resourceRows,
} from "./preflight";

const checksum = (seed: string) => `sha256:${seed.repeat(64).slice(0, 64)}`;
const revisionId = "f".repeat(32);

/** 只写映射函数真正会读的字段，其余用类型断言补齐，避免 fixture 掩盖契约漂移。 */
function asset(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    path: "tb/test_fifo.py",
    role: "testbench",
    checksum: checksum("a"),
    size_bytes: 512,
    ...overrides,
  };
}

function stage(overrides: Partial<IdeStageCapability> = {}): IdeStageCapability {
  return {
    schema: 1, stage: "simulation", state: "ready", code: "ok", message: "",
    backend: "local", provider_id: null, recipe: "verilator-cocotb", max_attempts: 2, nodes: [],
    ...overrides,
  };
}

function previewWith(stages: IdeStageCapability[]): IdeVerificationPreview {
  return { stages } as unknown as IdeVerificationPreview;
}

it("maps the draft role vocabulary onto the plan one", () => {
  const mapped = mapDraftAssets([
    asset(),
    asset({ path: "tb/model.py", role: "reference_model" }),
    asset({ path: "tb/props.sv", role: "assertion" }),
    asset({ path: "tb/defs.sv", role: "constraint" }),
    asset({ path: "tb/Makefile", role: "verification_config" }),
  ], { expectedTests: 4 });
  expect(mapped.error).toBeNull();
  expect(mapped.skipped).toBe(0);
  expect(mapped.assets?.files.map((file) => file.role).sort()).toEqual(
    ["assertions", "constraints", "reference_model", "support", "testbench"]);
  expect(mapped.hasTestbench).toBe(true);
});

it("counts an unknown role as skipped instead of guessing one", () => {
  const mapped = mapDraftAssets([
    asset(),
    asset({ path: "tb/mystery.bin", role: "waveform_snapshot" }),
    { path: "tb/no_role.py", checksum: checksum("b"), size_bytes: 10 },
    null,
    "not an object",
  ], { expectedTests: 1 });
  expect(mapped.skipped).toBe(4);
  expect(mapped.assets?.files).toHaveLength(1);
});

it("treats paths case-insensitively so a renamed duplicate cannot slip in", () => {
  const mapped = mapDraftAssets([
    asset(),
    asset({ path: "TB/TEST_FIFO.PY", checksum: checksum("c") }),
  ], { expectedTests: 1 });
  expect(mapped.assets?.files).toHaveLength(1);
  expect(mapped.skipped).toBe(1);
});

it("refuses assets whose identity fields are not the shape the plan stores", () => {
  const mapped = mapDraftAssets([
    asset({ checksum: "md5:abcd" }),
    asset({ path: "tb/zero.py", size_bytes: 0 }),
    asset({ path: "tb/huge.py", size_bytes: 17 * 1024 * 1024 }),
    asset({ path: `${"deep/".repeat(60)}x.py` }),
    asset({ path: "   " }),
    asset({ size_bytes: 12.5 }),
  ], { expectedTests: 1 });
  expect(mapped.assets).toBeNull();
  expect(mapped.skipped).toBe(6);
  expect(mapped.error).toMatch(/role\/checksum the plan input accepts/);
});

it("orders files by a case-folded path so reordering the draft is not a new plan", () => {
  const first = mapDraftAssets([
    asset({ path: "tb/z_last.py", role: "verification_config" }),
    asset({ path: "tb/A_First.py" }),
  ], { expectedTests: 2 });
  const second = mapDraftAssets([
    asset({ path: "tb/A_First.py" }),
    asset({ path: "tb/z_last.py", role: "verification_config" }),
  ], { expectedTests: 2 });
  expect(first.assets?.files.map((file) => file.path)).toEqual(["tb/A_First.py", "tb/z_last.py"]);
  expect(JSON.stringify(first.assets)).toBe(JSON.stringify(second.assets));
});

it("caps the manifest at the server ceiling and reports what fell off", () => {
  const many = Array.from({ length: 70 }, (_, index) => asset({ path: `tb/test_${index.toString().padStart(3, "0")}.py` }));
  const mapped = mapDraftAssets(many, { expectedTests: 70 });
  expect(mapped.assets?.files).toHaveLength(64);
  expect(mapped.skipped).toBe(6);
});

it("separates an empty draft from a draft nothing could be read out of", () => {
  expect(mapDraftAssets([], { expectedTests: 1 }).error).toMatch(/records no verification assets/);
  expect(mapDraftAssets([asset({ role: "unknown_kind" })], { expectedTests: 1 }).error)
    .toMatch(/None of the draft assets/);
});

it("keeps a testbench-free manifest visible but refuses to call it complete", () => {
  const mapped = mapDraftAssets([asset({ path: "tb/model.py", role: "reference_model" })], { expectedTests: 1 });
  expect(mapped.hasTestbench).toBe(false);
  expect(mapped.error).toMatch(/at least one testbench file/);
  // 清单本身是有效数据，界面要能展示它，只有登记按钮必须禁用。
  expect(mapped.assets?.files).toHaveLength(1);
});

it("only accepts an entry file that is present in the manifest", () => {
  const mapped = mapDraftAssets([asset()], { entryFile: "tb/other.py", expectedTests: 1 });
  expect(mapped.assets).toBeNull();
  expect(mapped.error).toMatch(/entry_file must point at a listed asset/);
  expect(mapDraftAssets([asset()], { entryFile: "tb/test_fifo.py", expectedTests: 1 }).error).toBeNull();
  expect(mapDraftAssets([asset()], { entryFile: "", expectedTests: null as unknown as number }).error)
    .toMatch(/between 1 and 512/);
});

it("holds expected_tests to the stored range", () => {
  expect(mapDraftAssets([asset()], { expectedTests: 0 }).error).toMatch(/between 1 and 512/);
  expect(mapDraftAssets([asset()], { expectedTests: 513 }).error).toMatch(/between 1 and 512/);
  expect(mapDraftAssets([asset()], { expectedTests: 1.5 }).error).toMatch(/between 1 and 512/);
});

it("drops stages the plan cannot pin a delivery backend for", () => {
  const mapped = providersFromPreview(previewWith([
    stage(),
    stage({ stage: "agent_debug", recipe: "agent-repair" }),
    stage({ stage: "ppa", recipe: "openroad-estimate" }),
  ]));
  expect(mapped.providers.map((entry) => entry.stage)).toEqual(["simulation"]);
  expect(mapped.dropped.map((entry) => entry.stage)).toEqual(["agent_debug", "ppa"]);
  expect(mapped.dropped[0]!.reason).toMatch(/lint\/simulation\/formal/);
});

it("refuses a second backend for the same stage and an unusable recipe name", () => {
  const mapped = providersFromPreview(previewWith([
    stage(),
    stage({ recipe: "iverilog-vpi" }),
    stage({ stage: "lint", recipe: "Bad Recipe" }),
    stage({ stage: "formal", recipe: "" }),
  ]));
  expect(mapped.providers.map((entry) => entry.stage)).toEqual(["simulation"]);
  expect(mapped.dropped[0]!.reason).toMatch(/one delivery backend per stage/);
  expect(mapped.dropped[1]!.reason).toMatch(/no usable recipe/);
  expect(mapped.dropped[2]!.reason).toMatch(/no usable recipe/);
});

it("requires a provider id before it will pin a provider-backed stage", () => {
  expect(providersFromPreview(previewWith([stage({ backend: "provider" })])).providers).toHaveLength(0);
  const named = providersFromPreview(previewWith([stage({ backend: "provider", provider_id: "rv-1" })]));
  expect(named.providers[0]).toMatchObject({ backend: "provider", provider_id: "rv-1" });
  // 本地后端不能顺手带上一个 provider id。
  expect(providersFromPreview(previewWith([stage({ provider_id: "rv-1" })])).providers[0]!.provider_id).toBeNull();
});

it("keeps an unavailable stage but says out loud that it cannot run here", () => {
  const mapped = providersFromPreview(previewWith([
    stage({ state: "not_installed" }),
    stage({ stage: "formal", recipe: "sby-z3" , state: "license_unavailable" }),
    stage({ stage: "coverage", recipe: "verilator-cov", state: "unsupported" }),
  ]));
  expect(mapped.providers.map((entry) => entry.stage)).toEqual(["simulation", "formal", "coverage"]);
  expect(mapped.dropped.map((entry) => entry.reason)).toEqual([
    "the preflight marked this stage not_installed",
    "the preflight marked this stage license_unavailable",
    "the preflight marked this stage unsupported",
  ]);
  expect(mapped.hasSimulation).toBe(true);
});

it("reports a missing simulation stage instead of substituting another one", () => {
  const mapped = providersFromPreview(previewWith([stage({ stage: "lint", recipe: "verilator-lint" })]));
  expect(mapped.hasSimulation).toBe(false);
  expect(mapped.providers.map((entry) => entry.stage)).toEqual(["lint"]);
  expect(providersFromPreview(null).providers).toEqual([]);
});

it("clamps attempt counts into the range the plan model accepts", () => {
  expect(providersFromPreview(previewWith([stage({ max_attempts: 0 })])).providers[0]!.max_attempts).toBe(1);
  expect(providersFromPreview(previewWith([stage({ max_attempts: 99 })])).providers[0]!.max_attempts).toBe(5);
  expect(providersFromPreview(previewWith([stage({ max_attempts: 2.9 })])).providers[0]!.max_attempts).toBe(2);
});

const pinInput = {
  revisionId,
  workflowVersionId: null,
  profileVersionId: null,
  topModule: "fifo",
  resources: { cpus: 2, memory_mib: 2048, timeout_s: 300 },
  acceptClamp: true,
  seed: null,
  repeats: 1,
  providers: providersFromPreview(previewWith([stage()])).providers,
  assets: mapDraftAssets([asset()], { expectedTests: 3 }).assets,
  notes: "",
  agentEnabled: false,
  maxGenerations: 0,
  maxIterations: 0,
  llmCallsBudget: 0,
};

it("lists every gap instead of silently disabling the pin action", () => {
  const draft = buildPinDraft({ ...pinInput, revisionId: "not-an-id", assets: null, providers: [], repeats: 0,
    resources: { cpus: 0, memory_mib: 0, timeout_s: 0 }, notes: "x".repeat(501) });
  expect(draft.pin).toBeNull();
  expect(draft.missing).toEqual([
    "A committed design revision must be selected.",
    "Verification assets could not be read from the selected revision.",
    "The simulation stage needs a delivery backend before an input can be pinned.",
    "repeats must be an integer between 1 and 10.",
    "resources.cpus must be a positive integer.",
    "resources.memory_mib must be a positive integer.",
    "resources.timeout_s must be a positive integer.",
    "notes must stay under 500 characters.",
  ]);
});

it("demands a seed once agent repair is enabled", () => {
  expect(buildPinDraft({ ...pinInput, agentEnabled: true }).missing)
    .toEqual(["Enabling agent repair requires a fixed seed so replays stay reproducible."]);
  expect(buildPinDraft({ ...pinInput, agentEnabled: true, seed: 7 }).missing).toEqual([]);
  expect(buildPinDraft({ ...pinInput, seed: -1 }).missing).toMatchObject([
    "seed must be an integer between 0 and 2147483647.",
  ]);
  expect(buildPinDraft({ ...pinInput, seed: 2 ** 31 }).missing).toMatchObject([
    "seed must be an integer between 0 and 2147483647.",
  ]);
});

it("builds a schema 2 pin without inventing a model reference", () => {
  const draft = buildPinDraft({ ...pinInput, workflowVersionId: "w".repeat(32), agentEnabled: true, seed: 7,
    maxGenerations: 2.9, maxIterations: 3.4, llmCallsBudget: 10, notes: "preflight approved" });
  expect(draft.missing).toEqual([]);
  expect(draft.pin).toMatchObject({
    schema: 2,
    revision_id: revisionId,
    workflow_version_id: "w".repeat(32),
    simulator_profile_version_id: null,
    top_module: "fifo",
    accept_clamp: true,
    seed: 7,
    agent: { enabled: true, max_generations: 2, max_iterations: 3, llm_calls_budget: 10, model_ref: null },
    notes: "preflight approved",
  });
});

it("copies nested inputs so later form edits cannot rewrite a built pin", () => {
  const resources = { cpus: 2, memory_mib: 2048, timeout_s: 300 };
  const providers = [{ stage: "simulation" as const, backend: "local" as const, provider_id: null,
    recipe: "verilator-cocotb", max_attempts: 2 }];
  const draft = buildPinDraft({ ...pinInput, resources, providers });
  resources.cpus = 99;
  providers.length = 0;
  expect(draft.pin?.resources.cpus).toBe(2);
  expect(draft.pin?.providers).toHaveLength(1);
});

it("shows requested and approved side by side with the clamp source", () => {
  const rows = resourceRows({ cpus: 8, memory_mib: 8192, timeout_s: 600 },
    { cpus: 4, memory_mib: 8192, timeout_s: 300 },
    [{ field: "cpus", requested: 8, approved: 4, source: "profile" },
      { field: "timeout_s", requested: 600, approved: 300, source: "host" }]);
  expect(rows).toEqual([
    { field: "cpus", requested: 8, approved: 4, source: "profile" },
    { field: "memory_mib", requested: 8192, approved: 8192, source: null },
    { field: "timeout_s", requested: 600, approved: 300, source: "host" },
  ]);
  expect(resourceRows(null, null)).toEqual([
    { field: "cpus", requested: null, approved: null, source: null },
    { field: "memory_mib", requested: null, approved: null, source: null },
    { field: "timeout_s", requested: null, approved: null, source: null },
  ]);
});

it("refuses to render a placeholder revision as an id", () => {
  expect(describeRevision(revisionId)).toBe(revisionId);
  expect(describeRevision("")).toBe("not fixed by this plan");
  expect(describeRevision("f".repeat(31))).toBe("not fixed by this plan");
  expect(describeRevision("F".repeat(32))).toBe("not fixed by this plan");
});
