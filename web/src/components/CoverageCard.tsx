/** 覆盖率卡：执行、质量、政策分别展示；缺失报告不推算命中。 */
import type { ApiClient } from "../api/client";
import type { CoverageMetric } from "../api/types";
import { formatPercent } from "../lib/format";
import { coverageExecutionPassed, coveragePercent, coverageQualityLabel } from "../lib/honesty";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { StatusBadge } from "./StatusBadge";

function MetricRow({ label, metric }: { label: string; metric: CoverageMetric | null }) {
  if (!metric) return <><dt>{label}</dt><dd>unknown — report unavailable</dd></>;
  const percent = coveragePercent(metric);
  return (
    <>
      <dt>{label}</dt>
      <dd>
        {metric.hit} / {metric.total} <span className="muted">({formatPercent(percent)})</span>
        <div className="bar" aria-hidden="true">
          <div className="bar-fill" style={{ width: `${percent ?? 0}%` }} />
        </div>
      </dd>
    </>
  );
}

interface CoverageCardProps {
  client: ApiClient;
  runId: string;
  group: StageGroup | undefined;
}

export function CoverageCard({ client, runId, group }: CoverageCardProps) {
  if (!group) {
    return <p className="muted">Coverage was not requested for this run.</p>;
  }
  const eda = group.final.eda;
  if (!eda || eda.kind !== "coverage") {
    return (
      <p className="muted">
        Coverage stage status {group.final.status}, but no coverage evidence is attached.
      </p>
    );
  }

  return (
    <div>
      <div className="row">
        <StatusBadge status={group.final.status} />
        <span className="muted">Stage result; execution and quality are shown separately below.</span>
      </div>
      <dl className="kv">
        <dt>Execution</dt><dd>{coverageExecutionPassed(eda) ? "PASSED — all required suites" : "not passed / incomplete"}</dd>
        <dt>Quality</dt><dd>{coverageQualityLabel(eda)}</dd>
        <dt>Policy</dt><dd>{eda.policy?.mode ?? "legacy / unknown"}</dd>
        <dt>Explicit thresholds</dt><dd>line {eda.policy?.thresholds?.line_min ?? "not configured"} / toggle {eda.policy?.thresholds?.toggle_min ?? "not configured"}</dd>
        <MetricRow label="Line (primary suite)" metric={eda.line} />
        <MetricRow label="Toggle (primary suite)" metric={eda.toggle} />
        <dt>Sim counts</dt>
        <dd>
          tests {eda.tests} / failures {eda.failures} / skipped {eda.skipped}{" "}
          <span className="muted">(expected {eda.expected_tests}, exit {eda.exit_code})</span>
        </dd>
      </dl>
      {eda.suites?.length ? eda.suites.map((suite) => (
        <div className="stack" key={suite.suite}>
          <div className="row"><span className="mono">{suite.suite}</span><StatusBadge status={suite.status} />
            <span className="muted">measurement {suite.measurement_status}</span></div>
          <p className="muted">{suite.simulation
            ? `XML tests ${suite.simulation.tests} / expected ${suite.expected_tests} / failures ${suite.simulation.failures} / skipped ${suite.simulation.skipped}`
            : `No trustworthy XML; registered tests ${suite.expected_tests}.`}</p>
          <dl className="kv"><MetricRow label="Line" metric={suite.line} /><MetricRow label="Toggle" metric={suite.toggle} /></dl>
          {suite.reason_code ? <p className="muted mono">{suite.reason_code}</p> : null}
          <div className="downloads">
            {suite.artifacts.map((artifact) => <DownloadButton key={`${artifact.name}-${artifact.version}`}
              client={client} runId={runId} artifact={artifact} label={artifact.filename ?? artifact.name} />)}
          </div>
        </div>
      )) : null}
      <p className="muted">Different suite denominators are not summed. Raw coverage.dat, conversion logs and XML remain separate evidence.
        Missing or zero-denominator reports are unknown; quality cannot replace simulation PASS.</p>
      <div className="downloads">
        {eda.execution ? <DownloadButton client={client} runId={runId} artifact={eda.execution} label="execution report" /> : null}
        {eda.results_xml ? <DownloadButton client={client} runId={runId} artifact={eda.results_xml} label="results.xml" /> : null}
      </div>
    </div>
  );
}
