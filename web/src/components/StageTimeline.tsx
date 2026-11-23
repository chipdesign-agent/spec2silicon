/** 阶段时间线：最终结论取最大 attempt，历史尝试折叠保留。 */
import type { ApiClient } from "../api/client";
import { shortChecksum } from "../lib/format";
import { STAGE_LABELS, type StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { StatusBadge } from "./StatusBadge";

interface StageTimelineProps {
  client: ApiClient;
  runId: string;
  groups: StageGroup[];
}

export function StageTimeline({ client, runId, groups }: StageTimelineProps) {
  if (groups.length === 0) {
    return <p className="muted">The report contains no stage results.</p>;
  }

  return (
    <ol className="timeline">
      {groups.map((group) => (
        <li key={group.stage} className="timeline-item">
          <div className="timeline-head">
            <span className="stage-name">{STAGE_LABELS[group.stage]}</span>
            <StatusBadge status={group.final.status} />
            {group.final.attempt > 0 ? (
              <span className="muted">attempt {group.final.attempt}</span>
            ) : null}
            <span className="muted mono">rtl {shortChecksum(group.final.rtl_checksum)}</span>
            {group.final.reason_code ? (
              <span className="muted mono">reason {group.final.reason_code}</span>
            ) : null}
          </div>
          {group.final.artifacts.length > 0 ? (
            <div className="timeline-artifacts">
              {group.final.artifacts.map((ref) => (
                <DownloadButton
                  key={`${ref.name}@${ref.version}`}
                  client={client}
                  runId={runId}
                  artifact={ref}
                  label={ref.filename}
                />
              ))}
            </div>
          ) : null}
          {group.previous.length > 0 ? (
            <details className="timeline-history">
              <summary>{group.previous.length} earlier attempt(s)</summary>
              <ul>
                {group.previous.map((attempt) => (
                  <li key={attempt.attempt}>
                    <span className="muted">attempt {attempt.attempt}</span>{" "}
                    <StatusBadge status={attempt.status} />{" "}
                    <span className="muted mono">rtl {shortChecksum(attempt.rtl_checksum)}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
