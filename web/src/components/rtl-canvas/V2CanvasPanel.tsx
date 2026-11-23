/**
 * v2 只读画布：不依赖企业会话，直接用本 run 的归档报告投影结构与轨迹。
 *
 * 三条诚实边界：
 * - 结构只来自归档 Specification 的端口声明（``declared_only``）；没有 parser 输出就不画实例与连线，
 *   也绝不按信号名猜拓扑。归档规格读不出来时，宁可留空，也不拿"当前设计目录"顶替（那可能不是本次 run）。
 * - 轨迹逐条来自报告的 stage 结果；``PENDING`` 显示为 not run，不是 PASSED。
 * - 本面板所有动作都是站内跳转（RTL 源码 / Evidence / Artifacts）；局部改进与重跑计划在企业控制台。
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { ApiClient } from "../../api/client";
import { artifactText } from "../../api/client";
import type {
  CanvasNodeAnchorV3,
  CanvasStageNodeV3,
  CanvasToolBadgeV3,
} from "../../api/enterprise";
import type { ArtifactRef, DesignSpec, RunDetail } from "../../api/types";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { executionLabel, executionTone, shortDigest } from "../../lib/canvas";
import {
  buildV2Anchors,
  buildV2Projection,
  buildV2Trajectory,
  parseDesignSpec,
} from "../../lib/canvasV2";
import { errorMessage } from "../../lib/errors";
import { Panel } from "../Panel";
import { StructureView } from "./StructureView";
import { TrajectoryView } from "./TrajectoryView";

export interface V2CanvasProps {
  client: ApiClient;
  run: RunDetail;
  /** 打开 RTL 页签并定位文件（``line`` 为 null 时只选文件）。 */
  onOpenRtl: (path: string, line: number | null) => void;
  onOpenEvidence: () => void;
  onOpenArtifacts: () => void;
}

const SPEC_LIMIT = 4 * 1024 * 1024;

type SpecSource = "specification" | "designs" | "none";

interface SpecLoad {
  spec: DesignSpec | null;
  source: SpecSource;
  problem: string | null;
}

/** 依赖键：只随产物身份变化而变，避免每次轮询都重新下载规格。 */
function refKey(ref: ArtifactRef | null | undefined): string {
  return ref === null || ref === undefined
    ? "none"
    : `${ref.name}@${ref.version}#${ref.checksum}`;
}

function abortError(): DOMException {
  return new DOMException("aborted", "AbortError");
}

async function readArchivedSpec(
  client: ApiClient,
  run: RunDetail,
  signal: AbortSignal,
): Promise<SpecLoad> {
  const report = run.report;
  if (!report) {
    return { spec: null, source: "none", problem: null };
  }

  if (report.specification) {
    try {
      const file = await client.fetchArtifact(run.run_id, report.specification, signal);
      if (signal.aborted) {
        throw abortError();
      }
      const text = await artifactText(file, report.specification, SPEC_LIMIT, true);
      if (signal.aborted) {
        throw abortError();
      }
      const spec = parseDesignSpec(JSON.parse(text) as unknown);
      if (spec !== null) {
        return { spec, source: "specification", problem: null };
      }
      return {
        spec: null,
        source: "none",
        problem:
          "The archived specification is not in a readable shape; ports are not drawn. Nothing is borrowed from the current design catalogue.",
      };
    } catch (cause) {
      if (signal.aborted || (cause instanceof DOMException && cause.name === "AbortError")) {
        throw cause;
      }
      return {
        spec: null,
        source: "none",
        problem: `The archived specification could not be read: ${errorMessage(cause)}`,
      };
    }
  }

  // 旧报告没有规格产物；退回到当前设计目录，并明确标注来源不是本次 run。
  try {
    const config = await client.designConfiguration(
      run.design,
      report.verification_package ?? "legacy",
      report.parameters ?? undefined,
      signal,
    );
    if (signal.aborted) {
      throw abortError();
    }
    const spec = parseDesignSpec(config.specification);
    return spec === null
      ? { spec: null, source: "none", problem: "The design catalogue returned no readable ports." }
      : { spec, source: "designs", problem: null };
  } catch (cause) {
    if (signal.aborted || (cause instanceof DOMException && cause.name === "AbortError")) {
      throw cause;
    }
    return {
      spec: null,
      source: "none",
      problem: `No specification artifact and the design catalogue is unreadable: ${errorMessage(cause)}`,
    };
  }
}

function defaultV2NodeId(
  nodes: readonly CanvasStageNodeV3[],
  anchors: readonly CanvasNodeAnchorV3[],
): string | null {
  const broken = nodes.find((node) =>
    ["failed", "timeout", "blocked", "error", "interrupted"].includes(node.execution_status),
  );
  return broken?.node_id ?? nodes[0]?.node_id ?? anchors[0]?.node_id ?? null;
}

/** 把工具徽章换成更直白的措辞；只影响本页文案，不改变状态语义。 */
function v2ToolLabel(tool: CanvasToolBadgeV3): string {
  switch (tool.state) {
    case "unbound":
      return "no tool recorded";
    case "selected":
      return "tool selected, not run";
    case "executed":
      return "tool ran";
    case "fallback":
      return "tool fallback";
    default:
      return "tool unknown";
  }
}

interface ReadOnlyAnchorProps {
  anchor: CanvasNodeAnchorV3;
  onOpenRtl: (path: string, line: number | null) => void;
  onOpenEvidence: () => void;
  onOpenArtifacts: () => void;
}

function ReadOnlyAnchor({ anchor, onOpenRtl, onOpenEvidence, onOpenArtifacts }: ReadOnlyAnchorProps) {
  return (
    <div className="canvas-anchor">
      <div className="row">
        <strong className="mono">{anchor.node_id}</strong>
        <span className={`badge badge-${executionTone(anchor.execution_status)}`}>
          {executionLabel(anchor.execution_status)}
        </span>
        <span className="badge badge-muted">read only</span>
        <span className="grow" />
        <button type="button" className="button" onClick={onOpenEvidence}>
          Open evidence
        </button>
        <button type="button" className="button" onClick={onOpenArtifacts}>
          Open artifacts
        </button>
      </div>

      <p className="muted">{anchor.reason}</p>

      <dl className="canvas-grid">
        <div>
          <dt>Stage</dt>
          <dd>
            {anchor.stage} · attempt {anchor.attempt + 1}
          </dd>
        </div>
        <div>
          <dt>Design</dt>
          <dd className="mono">{anchor.design_id}</dd>
        </div>
      </dl>

      <details className="canvas-fold">
        <summary>Identity details</summary>
        <dl className="canvas-grid">
          {anchor.graph_revision ? (
            <div>
              <dt>Graph revision</dt>
              <dd className="mono" title={anchor.graph_revision}>
                {shortDigest(anchor.graph_revision)}
              </dd>
            </div>
          ) : null}
          {anchor.bundle_digest ? (
            <div>
              <dt>Bundle digest</dt>
              <dd className="mono" title={anchor.bundle_digest}>
                {shortDigest(anchor.bundle_digest)}
              </dd>
            </div>
          ) : null}
          {anchor.rtl_checksum ? (
            <div>
              <dt>RTL checksum</dt>
              <dd className="mono" title={anchor.rtl_checksum}>
                {shortDigest(anchor.rtl_checksum)}
              </dd>
            </div>
          ) : null}
          <div>
            <dt>Anchor id</dt>
            <dd className="mono">{anchor.anchor_id}</dd>
          </div>
        </dl>
        <p className="muted">
          Attempt 1 is the first execution of a stage; later attempts are retries after a failure.
          Missing digests mean the archive recorded none for this stage, not that they matched.
        </p>
      </details>

      <section>
        <h3>Files (candidate RTL for this run)</h3>
        {anchor.files.length === 0 ? (
          <p className="muted">No candidate RTL is recorded for this stage.</p>
        ) : (
          <>
            <p className="muted">
              A stage does not own the file edition; these are the run's candidate RTL files and
              open read-only in the RTL tab.
            </p>
            <ul className="canvas-file-list">
              {anchor.files.map((file) => (
                <li key={file.path}>
                  <button
                    type="button"
                    className="link-button mono"
                    onClick={() => onOpenRtl(file.path, null)}
                  >
                    {file.path}
                  </button>
                  <span className="badge badge-muted">v{file.version}</span>
                  <span className="mono muted" title={file.checksum}>
                    {shortDigest(file.checksum)}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section>
        <h3>Diagnostics</h3>
        {anchor.source_locations.length === 0 ? (
          <p className="muted">No source locations recorded for this stage.</p>
        ) : (
          <ul className="canvas-diagnostic-list">
            {anchor.source_locations.map((location) => (
              <li key={`${location.path}:${location.line}:${location.column ?? 0}`}>
                <button
                  type="button"
                  className="link-button mono"
                  onClick={() => onOpenRtl(location.path, location.line)}
                >
                  {location.path}:{location.line}
                  {location.column === null ? "" : `:${location.column}`}
                </button>{" "}
                <span className={`badge badge-${location.severity === "error" ? "bad" : "warn"}`}>
                  {location.severity}
                </span>{" "}
                <span className="muted">{location.tool}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3>Evidence</h3>
        {anchor.evidence.length === 0 ? (
          <p className="muted">This stage archived no artifacts.</p>
        ) : (
          <ul className="canvas-evidence-list">
            {anchor.evidence.map((ref) => (
              <li key={`${ref.name}:${ref.version}`}>
                <span className="mono">{ref.name}</span>{" "}
                <span className="badge badge-muted">
                  v{ref.version} · {ref.kind}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function V2CanvasPanel({
  client,
  run,
  onOpenRtl,
  onOpenEvidence,
  onOpenArtifacts,
}: V2CanvasProps) {
  const report = run.report;
  const specKey = refKey(report?.specification);
  const packageKey = report?.verification_package ?? "legacy";
  const paramsKey = JSON.stringify(report?.parameters ?? null);

  const loaded = useAbortableLoad<SpecLoad>(
    (signal) => readArchivedSpec(client, run, signal),
    [client, run.run_id, specKey, packageKey, paramsKey],
  );

  const spec = loaded.data?.spec ?? null;
  const projection = useMemo(() => buildV2Projection(run.design, spec), [run.design, spec]);
  const trajectory = useMemo(() => buildV2Trajectory(report), [report]);
  const anchors = useMemo(() => buildV2Anchors(report, trajectory), [report, trajectory]);

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  useEffect(() => {
    if (selectedNodeId !== null && anchors.some((item) => item.node_id === selectedNodeId)) {
      return;
    }
    setSelectedNodeId(defaultV2NodeId(trajectory, anchors));
  }, [anchors, trajectory, selectedNodeId]);

  const anchor = anchors.find((item) => item.node_id === selectedNodeId) ?? null;

  if (!report) {
    return (
      <Panel
        title="Run overview (read-only)"
        hint="Read-only projection of this run's archived report; nothing is drawn before a report exists."
      >
        <p className="muted">
          This run has no archived report yet, so there is nothing to project. The canvas never
          infers structure from the submitted request.
        </p>
      </Panel>
    );
  }

  const source = loaded.data?.source ?? "none";
  const sourceNote =
    source === "specification"
      ? "Ports come from this run's archived specification (byte integrity checked)."
      : source === "designs"
        ? "Legacy report without an archived specification: ports come from the current design catalogue and may differ from what this run actually built."
        : "No readable ports for this run: the structure panel shows no port list.";

  return (
    <Panel
      title="Run overview (read-only)"
      hint="Read-only: structure, trajectory and node anchors are rebuilt from this run's archived report. Nothing here writes or reruns."
      actions={
        <button type="button" className="button" onClick={loaded.refresh} disabled={loaded.loading}>
          {loaded.loading ? "Reloading…" : "Reload"}
        </button>
      }
    >
      {loaded.error ? <p className="inline-error">{errorMessage(loaded.error)}</p> : null}
      {loaded.data?.problem ? <p className="inline-error">{loaded.data.problem}</p> : null}
      <p className="muted">{sourceNote}</p>

      <div className="canvas-views">
        <section>
          <h3>Structure</h3>
          <StructureView projection={projection} />
          <div className="canvas-structure-action">
            <p className="muted">
              This overview only projects the run. To draw submodules, wires and widths yourself, use
              the editable Canvas: the drawing is stored in this browser and is not parsed from a run.
            </p>
            <Link className="button" to={`/canvas?design=${encodeURIComponent(run.design)}`}>
              Draw or edit this design
            </Link>
          </div>
        </section>
        <section>
          <h3>Trajectory</h3>
          <TrajectoryView
            nodes={trajectory}
            edges={[]}
            selectedNodeId={selectedNodeId}
            onSelectNode={setSelectedNodeId}
            toolLabel={v2ToolLabel}
          />
          <details className="canvas-fold">
            <summary>Reading this trajectory</summary>
            <p className="muted">
              The number after the dot is the attempt number: <span className="mono">spec.0</span> is
              attempt 1, <span className="mono">lint.1</span> is attempt 2. Attempt 1 runs first; later
              attempts are retries after a failure.
            </p>
            <p className="muted">
              Tool badges only say whether a real tool produced the stage: "tool ran" means one did,
              "no tool recorded" means the archive holds no tool evidence. Neither badge is a pass or
              fail verdict; the status badge is.
            </p>
          </details>
        </section>
      </div>

      <section>
        <h3>Node anchor</h3>
        {anchor === null ? (
          <p className="muted">No stage executions in this report, so no anchor can be selected.</p>
        ) : (
          <ReadOnlyAnchor
            anchor={anchor}
            onOpenRtl={onOpenRtl}
            onOpenEvidence={onOpenEvidence}
            onOpenArtifacts={onOpenArtifacts}
          />
        )}
      </section>
    </Panel>
  );
}
