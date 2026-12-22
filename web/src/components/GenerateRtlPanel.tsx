/**
 * 图 → RTL 候选面板：把当前块图 + 需求交给 v3 生成端点，产出候选源码。
 *
 * 边界：本面板只生产"候选"。它不写服务器草稿、不提交 revision、不产生任何 PASS；
 * "应用到草稿文件"只是把文本填进本地草稿，用户仍需自己保存、提交，并用真实仿真验证。
 */
import { useMemo, useState } from "react";

import { ApiError } from "../api/shared";
import type { DiagramGeneration, DiagramGenerationRequest, WorkspaceClient } from "../api/workspace";
import { parseDoc, scopeToLegacy } from "../lib/blockdiagram/doc";
import type { DesignGraph } from "../lib/rtlDesign";
import { WorkspaceModelPicker } from "./WorkspaceModelPicker";

/** 与后端 MIN_REQUIREMENT_CHARS 对齐，避免发一个必然 422 的请求。 */
const MIN_REQUIREMENT = 8;

/**
 * 把当前 scope 的图映射成生成请求的载荷。
 *
 * 没有端口的块无法描述任何行为，会被略过；引用它们的连线也一并略过，否则后端会把
 * 它们判成 net-broken。io 块缺顶层方向时直接拒绝，不猜一个方向。
 */
export function buildGenerationPayload(
  graph: DesignGraph | null,
  base: { designKey: string; topModule: string; requirement: string },
): { ok: true; payload: DiagramGenerationRequest; skipped: number } | { ok: false; reason: string } {
  if (!graph) return { ok: false, reason: "The draft has no readable block diagram." };
  const kept = graph.modules.filter((module) => module.ports.length > 0);
  if (!kept.length) return { ok: false, reason: "The diagram has no blocks with ports." };
  const directionless = kept.filter((module) => module.kind === "io" && !module.io_direction);
  if (directionless.length) {
    return {
      ok: false,
      reason: `Set the top-level direction for: ${directionless.map((module) => module.name).join(", ")}.`,
    };
  }
  const ids = new Set(kept.map((module) => module.id));
  return {
    ok: true,
    skipped: graph.modules.length - kept.length,
    payload: {
      design_key: base.designKey,
      top_module: base.topModule,
      requirement: base.requirement,
      blocks: kept.map((module) => ({
        id: module.id,
        name: module.name,
        kind: module.kind,
        width: module.width,
        depth: module.depth ?? null,
        io_direction: module.kind === "io" ? (module.io_direction ?? null) : null,
        ports: module.ports.map((port) => ({
          id: port.id,
          name: port.name,
          direction: port.direction,
          width: port.width,
        })),
      })),
      nets: graph.nets
        .filter((net) => ids.has(net.from_module) && ids.has(net.to_module))
        .map((net) => ({
          from_module: net.from_module,
          from_port: net.from_port,
          to_module: net.to_module,
          to_port: net.to_port,
        })),
    },
  };
}

function describe(cause: unknown): string {
  if (cause instanceof ApiError) return `${cause.code || "REQUEST_FAILED"} (${cause.status})`;
  return cause instanceof Error ? cause.message : "Request failed.";
}

interface GenerateRtlPanelProps {
  api: WorkspaceClient;
  designId: string;
  /** 生成必须挂在登记的 design_key / top_module 上，不能用草稿里的可编辑值。 */
  designKey: string;
  topModule: string;
  draftTopModule: string;
  existingPaths: readonly string[];
  diagram: Record<string, unknown> | null | undefined;
  disabled: boolean;
  onApply: (generated: DiagramGeneration) => void;
}

export function GenerateRtlPanel({
  api,
  designId,
  designKey,
  topModule,
  draftTopModule,
  existingPaths,
  diagram,
  disabled,
  onApply,
}: GenerateRtlPanelProps): JSX.Element {
  const [requirement, setRequirement] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>("");
  const [result, setResult] = useState<DiagramGeneration | null>(null);
  const graph = useMemo(() => {
    const doc = parseDoc(diagram ?? null);
    return doc ? scopeToLegacy(doc, null) : null;
  }, [diagram]);
  const ready = !disabled && !busy && requirement.trim().length >= MIN_REQUIREMENT;
  const collisions = result ? result.files.filter((file) => existingPaths.includes(file.path)) : [];

  async function generate() {
    const built = buildGenerationPayload(graph, {
      designKey,
      topModule,
      requirement: requirement.trim(),
    });
    if (!built.ok) {
      setError(built.reason);
      setResult(null);
      return;
    }
    setBusy(true);
    setError("");
    try {
      setResult(await api.generate(designId, built.payload));
    } catch (cause) {
      setResult(null);
      setError(describe(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset disabled={disabled} className="stack panel">
      <legend>Generate RTL from diagram</legend>
      <div className="workspace-model-inline"><WorkspaceModelPicker /></div>
      <p>
        Produces a <strong>candidate</strong> source from the block diagram and the requirement above. The
        diagram&rsquo;s io blocks become the top-level ports; nothing is written to the draft until you apply
        it. A candidate is not a result: only a run with real simulation evidence can pass.
      </p>
      {draftTopModule !== topModule ? (
        <p role="note">
          Generation is pinned to the registered top module <code>{topModule}</code>; the draft currently says{" "}
          <code>{draftTopModule}</code>.
        </p>
      ) : null}
      <label>
        Requirement
        <textarea
          rows={4}
          maxLength={4000}
          value={requirement}
          onChange={(event) => setRequirement(event.target.value)}
          placeholder="Behaviour, reset, and corner cases the RTL must satisfy."
        />
      </label>
      <div className="row wrap">
        <button type="button" disabled={!ready} onClick={() => void generate()}>
          {busy ? "Generating…" : "Generate candidate RTL"}
        </button>
        {requirement.trim().length < MIN_REQUIREMENT ? (
          <span>At least {MIN_REQUIREMENT} characters of requirement.</span>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="inline-error">
          {error}
        </p>
      ) : null}
      {result ? (
        <div className="stack">
          <p>
            {result.files.length} file(s) · {result.ports.length} top-level ports · attempt {result.attempts} ·{" "}
            specification from {result.spec_source}
            {result.spec_digest ? ` (${result.spec_digest.slice(0, 12)}…)` : ""} · {result.provenance}
          </p>
          {result.checks.length ? (
            <ul>
              {result.checks.map((check) => (
                <li key={check}>{check}</li>
              ))}
            </ul>
          ) : null}
          {result.warnings.length ? (
            <div>
              <h3>Warnings</h3>
              <ul>
                {result.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <p>
            Ports:{" "}
            {result.ports
              .map((port) => `${port.direction} ${port.name}[${port.width}]`)
              .join(", ")}
          </p>
          {result.files.map((file) => (
            <details key={file.path}>
              <summary>
                {file.path} · {file.role}
              </summary>
              <pre>{file.text}</pre>
            </details>
          ))}
          <p>{result.disclaimer}</p>
          <div className="row wrap">
            <button type="button" onClick={() => onApply(result)}>
              Apply to draft files
            </button>
            {collisions.length ? (
              <span>Overwrites: {collisions.map((file) => file.path).join(", ")}</span>
            ) : null}
          </div>
        </div>
      ) : null}
    </fieldset>
  );
}
