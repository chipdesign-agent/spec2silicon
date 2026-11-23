/** 后端证据：演示级指标，drc/timing 口径原文照抄，并固定标注非签核。 */
import type { ApiClient } from "../api/client";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { EvidenceNote } from "./EvidenceNote";
import { StatusBadge } from "./StatusBadge";

const DRC_SCOPE_NOTE: Record<string, string> = {
  detailed_router_only: "DRC counts only cover the detailed router, not the full rule deck.",
};

const TIMING_SCOPE_NOTE: Record<string, string> = {
  single_corner_global_route_estimate:
    "Timing is a single-corner global-route estimate, not multi-corner sign-off.",
};

interface BackendCardProps {
  client: ApiClient;
  runId: string;
  group: StageGroup | undefined;
}

export function BackendCard({ client, runId, group }: BackendCardProps) {
  if (!group) {
    return <p className="muted">The backend flow was not requested for this run.</p>;
  }
  const eda = group.final.eda;
  if (!eda || eda.kind !== "backend") {
    return (
      <p className="muted">
        Backend stage status {group.final.status}, but no backend evidence is attached.
      </p>
    );
  }

  return (
    <div>
      <div className="row">
        <StatusBadge status={eda.tool_status} />
        <span className="badge badge-muted">signoff: false</span>
        <span className="muted">
          PDK {eda.pdk} · isolation {eda.isolation}
        </span>
      </div>
      <dl className="kv">
        <dt>Flow steps</dt>
        <dd>
          {eda.flow_steps.length > 0 ? (
            <span className="mono">{eda.flow_steps.join(" → ")}</span>
          ) : (
            "n/a"
          )}
        </dd>
        <dt>Area</dt>
        <dd>{eda.area_um2 === null ? "n/a" : `${eda.area_um2} µm²`}</dd>
        <dt>WNS</dt>
        <dd>{eda.wns_ns === null ? "n/a" : `${eda.wns_ns} ns`}</dd>
        <dt>DRC</dt>
        <dd>{eda.drc_violations === null ? "n/a" : eda.drc_violations}</dd>
        <dt>DRC scope</dt>
        <dd>
          <span className="mono">{eda.drc_scope}</span>
          <div className="muted">{DRC_SCOPE_NOTE[eda.drc_scope] ?? ""}</div>
        </dd>
        <dt>Timing scope</dt>
        <dd>
          <span className="mono">{eda.timing_scope}</span>
          <div className="muted">{TIMING_SCOPE_NOTE[eda.timing_scope] ?? ""}</div>
        </dd>
      </dl>
      <div className="downloads">
        <DownloadButton client={client} runId={runId} artifact={eda.report} label="backend report" />
      </div>
      <EvidenceNote>
        Demo-level OpenROAD numbers only. They are not a tape-out sign-off and do not replace the
        simulation gate.
      </EvidenceNote>
    </div>
  );
}
