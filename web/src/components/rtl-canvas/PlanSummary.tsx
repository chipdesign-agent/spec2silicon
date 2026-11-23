/** 重跑/回退计划摘要：只说明入口与 required 阶段，明确没有启动执行。 */
import type { CanvasPlanViewV3 } from "../../api/enterprise";
import { shortDigest } from "../../lib/canvas";

export function PlanSummary({ view }: { view: CanvasPlanViewV3 }) {
  const plan = view.plan;
  return (
    <div className="canvas-plan">
      <div className="row">
        <span className={`badge badge-${plan.mode === "new_run" ? "info" : "warn"}`}>{plan.mode}</span>
        <span className="badge badge-muted">entry: {plan.entry}</span>
        {view.execution_started === false ? (
          <span className="badge badge-muted">no execution started</span>
        ) : null}
        {plan.requires_confirmation ? <span className="badge badge-warn">confirmation required</span> : null}
      </div>
      <p>{plan.reason}</p>
      <dl className="canvas-grid">
        <div>
          <dt>Required stages</dt>
          <dd className="mono">{plan.required_stages.join(", ") || "none"}</dd>
        </div>
        <div>
          <dt>Reused stages</dt>
          <dd className="mono">{plan.reused_stages.join(", ") || "none"}</dd>
        </div>
        <div>
          <dt>Invalidated stages</dt>
          <dd className="mono">{plan.invalidated_stages.join(", ") || "none"}</dd>
        </div>
        <div>
          <dt>Reused evidence</dt>
          <dd className="mono">
            {plan.evidence_reused.length === 0
              ? "none"
              : plan.evidence_reused.map((ref) => `${ref.name}@v${ref.version}`).join(", ")}
          </dd>
        </div>
      </dl>
      {plan.notes.length > 0 ? (
        <ul className="canvas-notes">
          {plan.notes.map((note) => (
            <li key={note} className="muted">
              {note}
            </li>
          ))}
        </ul>
      ) : null}
      {view.note ? <p className="muted">{view.note}</p> : null}
    </div>
  );
}

export function ConfirmedSummary({
  entry,
  requiredStages,
  manifestChecksum,
  note,
}: {
  entry: string;
  requiredStages: readonly string[];
  manifestChecksum: string;
  note: string;
}) {
  return (
    <div className="canvas-plan">
      <div className="row">
        <span className="badge badge-info">patch confirmed</span>
        <span className="badge badge-muted">entry: {entry}</span>
        <span className="badge badge-muted">no execution started</span>
      </div>
      <p>
        Manifest checksum <span className="mono">{shortDigest(manifestChecksum)}</span> · required{" "}
        <span className="mono">{requiredStages.join(", ") || "none"}</span>
      </p>
      <p className="muted">{note}</p>
    </div>
  );
}
