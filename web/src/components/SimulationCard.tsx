/** 仿真证据卡：计数全部来自 results.xml，通过与否用服务端同一规则重算。 */
import { useState } from "react";

import type { ApiClient } from "../api/client";
import { simulationPassed } from "../lib/honesty";
import type { SignalLinking } from "../lib/signalLines";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { StatusBadge } from "./StatusBadge";
import { WaveformPreview } from "./WaveformPreview";

interface SimulationCardProps {
  client: ApiClient;
  runId: string;
  label: string;
  group: StageGroup | undefined;
  /** 波形与 RTL 的联动句柄；不传则波形不提供联动动作。 */
  linking?: SignalLinking;
  /** 带信号链接进来时默认展开波形；只在挂载时生效，之后用户可以自行收起。 */
  autoOpenWave?: boolean;
}

export function SimulationCard({
  client,
  runId,
  label,
  group,
  linking,
  autoOpenWave = false,
}: SimulationCardProps) {
  const [showWave, setShowWave] = useState(autoOpenWave);

  if (!group) {
    return <p className="muted">No {label.toLowerCase()} stage in this report.</p>;
  }
  const simulation = group.final.simulation;
  if (!simulation) {
    return (
      <p className="muted">
        {label}: stage status {group.final.status}, but no simulation evidence is attached.
      </p>
    );
  }

  const passed = group.final.status === "PASSED" && simulationPassed(simulation);
  const suites = [simulation, ...(simulation.additional_suites ?? [])];
  const hidden = group.stage === "hidden";

  return (
    <div className="sim-card">
      <div className="row">
        <StatusBadge status={passed ? "PASSED" : group.final.status === "PASSED" ? "FAILED" : group.final.status} />
        <strong>{label}</strong>
        <span className="muted">counts parsed from results.xml</span>
      </div>
      <dl className="kv">
        <dt>Tests</dt>
        <dd>
          {simulation.tests} <span className="muted">(expected {simulation.expected_tests})</span>
        </dd>
        <dt>Failures</dt>
        <dd>{simulation.failures}</dd>
        <dt>Skipped</dt>
        <dd>{simulation.skipped}</dd>
        <dt>Exit code</dt>
        <dd>
          {simulation.exit_code}
          {simulation.timed_out ? <span className="badge badge-warn"> TIMEOUT</span> : null}
        </dd>
      </dl>
      <p className="muted">执行通过必须包含全部 {suites.length} 个登记 suite；测试数量不表示验证强度。
        functional：{hidden ? "不公开私有采样" : simulation.functional?.status ?? "legacy / unknown"}，与执行状态分离。</p>
      <table className="table table-tight">
        <thead><tr><th>Suite</th><th>执行</th><th>实际 / 预期 tests</th><th>Failures / skipped</th><th>来源</th></tr></thead>
        <tbody>{suites.map((suite, index) => <tr key={index}>
          <td className="mono">{hidden ? `隐藏 suite ${index + 1}` : suite.suite ?? "legacy / unknown"}</td>
          <td><StatusBadge status={simulationPassed({ ...suite, additional_suites: [] }) ? "PASSED" : "FAILED"} /></td>
          <td>{suite.tests} / {suite.expected_tests}</td><td>{suite.failures} / {suite.skipped}</td>
          <td>{hidden ? "私有原始证据不在此新增下载面" : <>
            <DownloadButton client={client} runId={runId} artifact={suite.results_xml} label={`suite ${index + 1} XML`} />
            <DownloadButton client={client} runId={runId} artifact={suite.execution} label={`suite ${index + 1} execution`} />
            {suite.run_configuration ? <DownloadButton client={client} runId={runId} artifact={suite.run_configuration} label="执行配置" /> : null}
          </>}</td>
        </tr>)}</tbody>
      </table>
      {!hidden && simulation.expected_test_ids?.length ? <details>
        <summary>原生 XML 测试库存</summary>
        <p className="mono">登记：{simulation.expected_test_ids.join(", ")}</p>
        <p className="mono">实际：{simulation.test_ids?.join(", ") || "unknown"}</p>
      </details> : null}
      <details><summary>证据身份</summary>
        <dl className="kv"><dt>bundle_digest</dt><dd className="mono">{simulation.bundle_digest ?? "legacy / unknown"}</dd>
          <dt>verification_digest</dt><dd className="mono">{simulation.verification_digest ?? "legacy / unknown"}</dd></dl>
      </details>
      <div className="downloads">
        <DownloadButton client={client} runId={runId} artifact={simulation.results_xml} label="results.xml" />
        <DownloadButton client={client} runId={runId} artifact={simulation.execution} label="execution report" />
        {simulation.failure_window ? (
          <DownloadButton
            client={client}
            runId={runId}
            artifact={simulation.failure_window}
            label="failure window"
          />
        ) : null}
        {simulation.waveform ? (
          <button
            type="button"
            className="link-button"
            aria-expanded={showWave}
            onClick={() => setShowWave((open) => !open)}
          >
            {showWave ? "hide waveform" : "view waveform"}
          </button>
        ) : null}
        {simulation.waveform ? (
          <DownloadButton client={client} runId={runId} artifact={simulation.waveform} label="waveform" />
        ) : null}
      </div>
      {showWave && simulation.waveform ? (
        <div className="waveform-panel">
          <WaveformPreview
            client={client}
            runId={runId}
            artifact={simulation.waveform}
            linking={linking}
          />
        </div>
      ) : null}
    </div>
  );
}
