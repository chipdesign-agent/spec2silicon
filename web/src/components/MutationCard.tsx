/** 变异执行与质量分开；私有 XML、变换真值不下载、不预览。 */
import type { ApiClient } from "../api/client";
import { formatPercent } from "../lib/format";
import { mutationMetrics, mutationQuality } from "../lib/mutation";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { StatusBadge } from "./StatusBadge";

interface Props { client: ApiClient; runId: string; group: StageGroup | undefined }

export function MutationCard({ client, runId, group }: Props) {
  if (!group) return <p className="muted">not_run — no mutation stage evidence in this report.</p>;
  const evidence = group.final.eda;
  if (!evidence || evidence.kind !== "mutation") return <p className="muted">
    Stage {group.final.status}; mutation evidence unavailable / unknown.
  </p>;
  const metrics = mutationMetrics(evidence);
  return <div className="stack">
    <StatusBadge status={group.final.status} />
    <dl className="kv">
      <dt>Campaign execution</dt><dd>{metrics.complete ? "complete" : "incomplete / not passed"}</dd>
      <dt>Quality</dt><dd>{mutationQuality(evidence)}</dd>
      <dt>Policy</dt><dd>{evidence.policy.mode}; minimum {evidence.policy.minimum_score ?? "not configured"}</dd>
      <dt>Golden control</dt><dd>{evidence.control.status} — {evidence.control.completed_suites} / {evidence.control.expected_suites} suites</dd>
      <dt>Registered denominator</dt><dd>{metrics.total} (retained regardless of invalid, timeout or blocked entries)</dd>
      <dt>Readable</dt><dd>{metrics.readable} / {metrics.total}</dd>
      <dt>Killed</dt><dd>{metrics.killed} / {metrics.total}</dd>
      <dt>Score</dt><dd>{metrics.score === null ? "unknown" : formatPercent(metrics.score)}</dd>
      <dt>Environment identity</dt><dd>{evidence.environment_known ? "recorded" : "unknown"}</dd>
    </dl>
    <div className="table-scroll"><table>
      <thead><tr><th>Opaque ID</th><th>Class</th><th>Public scene</th><th>Classification</th><th>Evidence digest</th></tr></thead>
      <tbody>{evidence.entries.map((entry) => <tr key={entry.id}>
        <td className="mono">{entry.id}</td><td>{entry.category}</td><td>{entry.scene}</td>
        <td>{entry.verdict}{entry.reason_code ? ` / ${entry.reason_code}` : ""}</td>
        <td className="mono">{entry.evidence_digest}</td>
      </tr>)}</tbody>
    </table></div>
    <p className="muted">KILLED requires a trustworthy native test failure. SURVIVED means the registered tests passed,
      not equivalence. An incomplete campaign has no quality conclusion. Raw evidence and transform truth are private;
      mutation quality cannot replace the candidate's public and hidden simulation PASS.</p>
    <DownloadButton client={client} runId={runId} artifact={evidence.report} label="Sanitized mutation report" />
  </div>;
}
