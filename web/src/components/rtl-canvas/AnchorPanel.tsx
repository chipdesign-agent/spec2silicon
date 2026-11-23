/**
 * 锚点面板：展示服务端重建的节点身份、文件、诊断与证据。
 *
 * 锚点身份与当前 Canvas 不一致、或服务端标注不可执行时，动作一律禁用；
 * 规格节点只提示从新 run 开始，不提供 RTL 局部动作。
 */
import type { CanvasNodeAnchorV3, CanvasViewV3 } from "../../api/enterprise";
import {
  anchorDrift,
  executionLabel,
  executionTone,
  shortDigest,
} from "../../lib/canvas";

interface AnchorPanelProps {
  anchor: CanvasNodeAnchorV3;
  view: CanvasViewV3;
  onRefine: () => void;
  onPlanRerun: () => void;
  planBusy?: boolean;
}

export function AnchorPanel({ anchor, view, onRefine, onPlanRerun, planBusy }: AnchorPanelProps) {
  const drift = anchorDrift(anchor, view);
  const blocked = !anchor.executable || drift !== null;

  return (
    <div className="canvas-anchor">
      <div className="row">
        <strong className="mono">{anchor.node_id}</strong>
        <span className={`badge badge-${executionTone(anchor.execution_status)}`}>
          {executionLabel(anchor.execution_status)}
        </span>
        {drift ? <span className="badge badge-bad">stale anchor</span> : null}
        {!anchor.executable ? <span className="badge badge-muted">read only</span> : null}
        <span className="grow" />
        <button type="button" className="button" onClick={onPlanRerun} disabled={planBusy || drift !== null}>
          Plan rerun from node
        </button>
        <button type="button" className="button" onClick={onRefine} disabled={blocked}>
          Refine locally
        </button>
      </div>

      {drift ? <p className="inline-error">{drift}</p> : null}
      {!anchor.executable && anchor.reason ? <p className="muted">{anchor.reason}</p> : null}

      <dl className="canvas-grid">
        <div>
          <dt>Stage · attempt</dt>
          <dd>
            {anchor.stage}.{anchor.attempt}
          </dd>
        </div>
        <div>
          <dt>Design</dt>
          <dd className="mono">{anchor.design_id}</dd>
        </div>
        <div>
          <dt>Graph revision</dt>
          <dd className="mono" title={anchor.graph_revision}>
            {shortDigest(anchor.graph_revision)}
          </dd>
        </div>
        <div>
          <dt>Bundle digest</dt>
          <dd className="mono" title={anchor.bundle_digest ?? ""}>
            {shortDigest(anchor.bundle_digest)}
          </dd>
        </div>
        <div>
          <dt>RTL checksum</dt>
          <dd className="mono" title={anchor.rtl_checksum ?? ""}>
            {shortDigest(anchor.rtl_checksum)}
          </dd>
        </div>
        <div>
          <dt>Anchor id</dt>
          <dd className="mono">{anchor.anchor_id}</dd>
        </div>
      </dl>

      <section>
        <h3>Files</h3>
        {anchor.files.length === 0 ? (
          <p className="muted">No file identity: this node offers no local action.</p>
        ) : (
          <ul className="canvas-file-list">
            {anchor.files.map((file) => (
              <li key={file.path}>
                <span className="mono">{file.path}</span>
                <span className="badge badge-muted">v{file.version}</span>
                <span className="mono muted" title={file.checksum}>
                  {shortDigest(file.checksum)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3>Diagnostics</h3>
        {anchor.source_locations.length === 0 ? (
          <p className="muted">No source locations recorded.</p>
        ) : (
          <ul className="canvas-diagnostic-list">
            {anchor.source_locations.map((location) => (
              <li key={`${location.path}:${location.line}:${location.column ?? 0}`}>
                <span className="mono">
                  {location.path}:{location.line}
                  {location.column === null ? "" : `:${location.column}`}
                </span>{" "}
                <span className={`badge badge-${location.severity === "error" ? "bad" : "warn"}`}>
                  {location.severity}
                </span>{" "}
                <span className="muted">{location.evidence.name}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3>Signals & assertions</h3>
        {anchor.signals.length === 0 && anchor.assertions.length === 0 ? (
          <p className="muted">None with an approved source; nothing is inferred from names.</p>
        ) : (
          <>
            {anchor.signals.length > 0 ? (
              <p>
                <span className="badge badge-info">signals · {anchor.signal_source}</span>{" "}
                <span className="mono">{anchor.signals.join(", ")}</span>
              </p>
            ) : null}
            {anchor.assertions.length > 0 ? (
              <p>
                <span className="badge badge-info">assertions · {anchor.assertion_source}</span>{" "}
                <span className="mono">{anchor.assertions.join(", ")}</span>
              </p>
            ) : null}
          </>
        )}
      </section>

      <section>
        <h3>Evidence</h3>
        {anchor.evidence.length === 0 ? (
          <p className="muted">No archived evidence for this node.</p>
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
        {anchor.logs.length > 0 ? (
          <p className="muted">
            Logs: <span className="mono">{anchor.logs.map((ref) => ref.name).join(", ")}</span>
          </p>
        ) : null}
      </section>
    </div>
  );
}
