import type { DownloadedArtifactV3, SpaceRefV3 } from "../api/enterprise";
import type { WorkspaceClient } from "../api/workspace";

export const MANIFEST_LIMIT = 4 * 1024 ** 2;
export const PREVIEW_LIMIT = 16 * 1024 ** 2;
export const DOWNLOAD_LIMIT = 64 * 1024 ** 2;
export interface Counts { tests: number; failures: number; skipped: number }
interface Attempt { run_id: string; job_id: string; attempt_id: string; fence: number; scope: SpaceRefV3 }
export interface ManifestArtifact {
  name: string; filename: string; checksum: string; size_bytes: number; attempt: Attempt;
}
interface NativeEvidence {
  result: ManifestArtifact; tool_execution: ManifestArtifact; input_receipt: ManifestArtifact;
  tool_trace?: ManifestArtifact | null;
}
interface RemoteSimulationEvidence {
  result: ManifestArtifact; expected_tests: number; counts: Counts;
  provider_version_id: string; collect_receipt_seq: number; input_digest: string;
}
export interface ManifestStage {
  stage_id: string; state: string; reason: string | null;
  publication: {
    outcome: string; outputs: { ref: ManifestArtifact }[];
    container_execution_id: string | null; remote_execution_id?: string | null;
    simulation?: (NativeEvidence & { expected_tests: number; counts: Counts; waveform?: ManifestArtifact | null; frozen_runtime?: ManifestArtifact | null })
      | (RemoteSimulationEvidence & { waveform?: null; frozen_runtime?: null }) | null;
    lint?: (NativeEvidence & { errors: number; warnings: number }) | null;
    advanced?: (NativeEvidence & { kind: string; verdict: string; attachments: ManifestArtifact[]; signoff: false; simulation_pass: false;
      metrics: Record<string, number | Record<string, number>> }) | null;
  } | null;
}
export interface ManifestValue {
  schema_version: 2; generation: number; state: string;
  run: { run_id: string; scope: SpaceRefV3; design_id: string; design_revision_id: string; snapshot_hash: string;
    binding_checksum: string; workflow_sha256: string; spec: { runtime_profile: string; runtime_profile_version: number } };
  stages: ManifestStage[];
}

function requireValue(ok: unknown, message = "Invalid manifest evidence."): asserts ok {
  if (!ok) throw new Error(message);
}
function record(value: unknown): Record<string, unknown> {
  requireValue(value !== null && typeof value === "object" && !Array.isArray(value));
  return value as Record<string, unknown>;
}
function array(value: unknown, max: number): unknown[] {
  requireValue(Array.isArray(value) && value.length <= max);
  return value;
}
const integer = (n: unknown, min = 0): n is number => Number.isSafeInteger(n) && (n as number) >= min;
const digest = (s: unknown): s is string => typeof s === "string" && /^sha256:[a-f0-9]{64}$/.test(s);
const text = (s: unknown): s is string => typeof s === "string" && s.length > 0;
const id = (s: unknown): s is string => typeof s === "string" && /^[a-f0-9]{32}$/.test(s);
const name = (s: unknown): s is string => typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$/.test(s);
const terminal = new Set(["PASSED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED"]);
function sameScope(value: unknown, scope: SpaceRefV3) {
  const actual = record(value);
  return actual.tenant === scope.tenant && actual.project === scope.project && actual.workspace === scope.workspace;
}

/** 只校验本视图使用的 schema v2 字段；未知版本拒绝解释，不从当前 Run 推断历史结果。 */
export function parseManifest(value: unknown, runId: string, version: number, scope: SpaceRefV3): ManifestValue {
  const root = record(value);
  requireValue(root.schema_version === 2, "Unsupported manifest schema version.");
  const run = record(root.run);
  requireValue(run.run_id === runId && root.generation === version && sameScope(run.scope, scope), "Manifest identity does not match the requested run, workspace or version.");
  requireValue(terminal.has(String(root.state)) && id(run.design_id) && id(run.design_revision_id));
  requireValue(digest(run.snapshot_hash) && digest(run.binding_checksum) && digest(run.workflow_sha256));
  const spec = record(run.spec);
  requireValue(text(spec.runtime_profile) && integer(spec.runtime_profile_version, 1));
  const stageNames = new Set<string>();
  for (const entry of array(root.stages, 64)) {
    const stage = record(entry);
    requireValue(name(stage.stage_id) && !stageNames.has(stage.stage_id));
    stageNames.add(stage.stage_id);
    requireValue(terminal.has(String(stage.state)) || stage.state === "SKIPPED_DEPENDENCY");
    requireValue(stage.reason === null || typeof stage.reason === "string");
    if (stage.publication === null) {
      requireValue(stage.state !== "PASSED", "A passed stage has no published evidence.");
      continue;
    }
    const pub = record(stage.publication);
    requireValue(pub.stage_id === stage.stage_id && pub.snapshot_hash === run.snapshot_hash);
    requireValue((pub.outcome === "PASSED" || pub.outcome === "FAILED") && pub.outcome === stage.state);
    const remoteExecutionId = pub.remote_execution_id ?? null;
    const containerExecutionId = pub.container_execution_id ?? null;
    const remoteExecution = remoteExecutionId !== null;
    requireValue(remoteExecution
      ? id(remoteExecutionId) && containerExecutionId === null
      : id(containerExecutionId), "Published stage must name exactly one container or remote execution.");
    const attempt = record(pub.attempt);
    requireValue(attempt.run_id === runId && sameScope(attempt.scope, scope) && id(attempt.job_id) && id(attempt.attempt_id) && integer(attempt.fence, 1));
    const references = new Map<string, string>();
    function ref(value: unknown) {
      const r = record(value);
      const a = record(r.attempt);
      requireValue(name(r.name) && name(r.filename) && digest(r.checksum) && integer(r.size_bytes) && r.size_bytes <= DOWNLOAD_LIMIT);
      requireValue(a.run_id === runId && sameScope(a.scope, scope) && a.attempt_id === attempt.attempt_id && a.job_id === attempt.job_id && a.fence === attempt.fence);
      const identity = `${r.filename}:${r.checksum}:${r.size_bytes}`;
      requireValue(!references.has(r.name) || references.get(r.name) === identity, "Conflicting artifact identities in manifest.");
      references.set(r.name, identity);
    }
    const native = [pub.simulation, pub.lint, pub.advanced].filter((v) => v != null);
    requireValue(native.length === 1);
    const evidence = record(native[0]);
    ref(evidence.result);
    if (pub.simulation != null && remoteExecution) {
      requireValue(id(evidence.provider_version_id) && integer(evidence.collect_receipt_seq, 1)
        && digest(evidence.input_digest) && record(evidence.result).filename === "results.xml"
        && evidence.tool_execution == null && evidence.input_receipt == null && evidence.tool_trace == null,
      "Remote simulation evidence is missing its provider, collect receipt or input identity.");
    } else {
      requireValue(!remoteExecution, "Only Cocotb simulation can be published from a remote provider.");
      ref(evidence.tool_execution); ref(evidence.input_receipt);
      if (evidence.tool_trace != null) ref(evidence.tool_trace);
    }
    const outputs = array(pub.outputs, 32);
    requireValue(pub.outcome !== "FAILED" || outputs.length === 0);
    for (const output of outputs) ref(record(output).ref);
    if (pub.simulation != null) {
      const counts = record(evidence.counts);
      requireValue(integer(evidence.expected_tests, 1) && integer(counts.tests) && integer(counts.failures) && integer(counts.skipped));
      requireValue(counts.failures + counts.skipped <= counts.tests);
      if (pub.outcome === "PASSED") requireValue(counts.tests === evidence.expected_tests && counts.failures === 0 && counts.skipped === 0);
      if (evidence.waveform != null) ref(evidence.waveform);
      if (evidence.frozen_runtime != null) ref(evidence.frozen_runtime);
    } else if (pub.lint != null) {
      requireValue(integer(evidence.errors) && integer(evidence.warnings));
    } else {
      requireValue(["formal", "synthesis", "netlist"].includes(String(evidence.kind)) && evidence.signoff === false && evidence.simulation_pass === false);
      requireValue(evidence.verdict === (pub.outcome === "PASSED" ? "PASS" : "FAIL"));
      for (const attachment of array(evidence.attachments, 3)) ref(attachment);
      const metrics = record(evidence.metrics);
      requireValue(Object.keys(metrics).length <= 64);
      for (const metric of Object.values(metrics)) {
        if (typeof metric === "number") requireValue(integer(metric));
        else { const nested = record(metric); requireValue(Object.keys(nested).length <= 4096); Object.values(nested).forEach((v) => requireValue(integer(v))); }
      }
    }
  }
  return value as ManifestValue;
}

export function stageDownloads(publication: ManifestStage["publication"]): ManifestArtifact[] {
  if (!publication) return [];
  const refs = new Map(publication.outputs.map(({ ref }) => [ref.name, ref]));
  const native = publication.simulation ?? publication.lint ?? publication.advanced;
  if (native) for (const ref of [native.result, "tool_execution" in native ? native.tool_execution : null,
    "input_receipt" in native ? native.input_receipt : null, "tool_trace" in native ? native.tool_trace : null,
    publication.simulation?.waveform, publication.simulation?.frozen_runtime, ...(publication.advanced?.attachments ?? [])]) {
    if (ref) refs.set(ref.name, ref);
  }
  return [...refs.values()];
}

/** HTTP 摘要只是声明；显示或导出前必须重算实际字节摘要。 */
export async function verifyDownload(file: DownloadedArtifactV3, checksum: string | null, version: number, size?: number, signal?: AbortSignal) {
  signal?.throwIfAborted();
  requireValue(digest(checksum) && file.checksum === checksum, "The downloaded artifact does not match the pinned checksum.");
  requireValue(file.version === String(version), "The downloaded artifact version does not match the pinned version.");
  requireValue(file.blob.size <= DOWNLOAD_LIMIT && (size === undefined || file.blob.size === size), "The downloaded artifact size does not match the pinned evidence.");
  requireValue(globalThis.crypto?.subtle, "Checksum verification requires a secure browser context (HTTPS or localhost).");
  const bytes = await file.blob.arrayBuffer();
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  signal?.throwIfAborted();
  const actual = `sha256:${Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
  requireValue(actual === checksum, "Artifact byte checksum mismatch. Evidence was not displayed or exported.");
  return file;
}

export async function loadManifest(api: WorkspaceClient, scope: SpaceRefV3, id: string, version: number, signal: AbortSignal, expected?: string | null) {
  const file = await api.manifest(id, version, signal);
  if (expected && file.checksum !== expected) throw new Error("The downloaded manifest does not match the run's published checksum.");
  requireValue(file.blob.size <= MANIFEST_LIMIT, "Manifest exceeds the size limit.");
  await verifyDownload(file, expected ?? file.checksum, version, undefined, signal);
  const value = parseManifest(JSON.parse(await file.blob.text()), id, version, scope);
  signal.throwIfAborted();
  return { file, value };
}

export interface Testcase {
  suite: string; name: string; classname: string; status: "PASSED" | "FAILED" | "ERROR" | "SKIPPED";
  seconds: number | null; detail: string;
}
export interface TestcaseReport { cases: Testcase[]; counts: Counts; consistent: boolean }

/** XML 只作文本解析，拒绝 DTD/实体；不执行或注入报告中的标记。 */
export function parseResultsXml(text: string, expected: Counts): TestcaseReport {
  if (text.length > PREVIEW_LIMIT || /<!\s*(?:DOCTYPE|ENTITY)\b/i.test(text)) throw new Error("Unsafe or oversized results.xml.");
  const doc = new DOMParser().parseFromString(text, "application/xml");
  if (doc.querySelector("parsererror") || !["testsuites", "testsuite"].includes(doc.documentElement.tagName)) throw new Error("The published results.xml is not well-formed JUnit XML.");
  const nodes = Array.from(doc.getElementsByTagName("testcase"));
  if (nodes.length > 10000) throw new Error("results.xml exceeds the testcase preview limit.");
  const cases = nodes.map((node): Testcase => {
    const children = Array.from(node.children);
    const error = children.find((child) => child.tagName === "error");
    const failure = children.find((child) => child.tagName === "failure");
    const skipped = children.find((child) => child.tagName === "skipped");
    const diagnostic = error ?? failure ?? skipped;
    const raw = node.getAttribute("time");
    const seconds = raw !== null && raw.trim() !== "" && Number.isFinite(Number(raw)) && Number(raw) >= 0 ? Number(raw) : null;
    return { suite: node.parentElement?.getAttribute("name") ?? "", name: node.getAttribute("name") ?? "(unnamed)",
      classname: node.getAttribute("classname") ?? "", seconds,
      status: error ? "ERROR" : failure ? "FAILED" : skipped ? "SKIPPED" : "PASSED",
      detail: diagnostic ? [diagnostic.getAttribute("message"), diagnostic.textContent].filter(Boolean).join("\n").slice(0, 32768) : "" };
  });
  const counts = { tests: cases.length, failures: cases.filter((c) => c.status === "FAILED" || c.status === "ERROR").length,
    skipped: cases.filter((c) => c.status === "SKIPPED").length };
  let consistent = Object.entries(counts).every(([k, v]) => v === expected[k as keyof Counts]);
  // 每个 suite 声明也必须与其子树一致；不能仅比较最外层汇总。
  for (const suite of [doc.documentElement, ...Array.from(doc.getElementsByTagName("testsuite"))]) {
    const children = Array.from(suite.getElementsByTagName("testcase"));
    const derived: Record<string, number> = { tests: children.length, failures: children.filter((n) => n.getElementsByTagName("failure").length).length,
      errors: children.filter((n) => n.getElementsByTagName("error").length).length, skipped: children.filter((n) => n.getElementsByTagName("skipped").length).length };
    for (const [key, count] of Object.entries(derived)) {
      const raw = suite.getAttribute(key);
      if (raw !== null && (!/^\d+$/.test(raw) || Number(raw) !== count)) consistent = false;
    }
  }
  return { cases, counts, consistent };
}
