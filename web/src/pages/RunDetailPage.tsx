/**
 * 运行详情：固定摘要头 + 分页签，页签状态写进 URL，便于分享与返回。
 *
 * 运行中没有阶段级数据（服务端在结束时一次性写报告），因此只显示真实状态与已耗时，
 * 不画进度条、不推测进行到哪一步。
 */
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { useApi } from "../api/provider";
import { ArtifactTable } from "../components/ArtifactTable";
import { BackendCard } from "../components/BackendCard";
import { CopyButton } from "../components/CopyButton";
import { CanvasTab } from "../components/rtl-canvas/CanvasTab";
import { CoverageCard } from "../components/CoverageCard";
import { MutationCard } from "../components/MutationCard";
import { DownloadButton } from "../components/DownloadButton";
import { ErrorsPanel } from "../components/ErrorsPanel";
import { EnterpriseRunPanel } from "../components/EnterpriseRunPanel";
import { ExportButton } from "../components/ExportButton";
import { FailureFixLinks } from "../components/FailureFixLinks";
import { FormalTable } from "../components/FormalTable";
import { Panel } from "../components/Panel";
import { RerunPanel } from "../components/RerunPanel";
import { RtlViewer } from "../components/RtlViewer";
import { SchematicPanel } from "../components/SchematicPanel";
import { SceneMatrix } from "../components/SceneMatrix";
import { SimulationCard } from "../components/SimulationCard";
import { StageTimeline } from "../components/StageTimeline";
import { StatusBadge } from "../components/StatusBadge";
import { SynthCard } from "../components/SynthCard";
import { useRun } from "../hooks/useRun";
import { useDesigns } from "../hooks/useDesigns";
import { countsLine, failedRun, relativeTime } from "../lib/consoleView";
import type { StageName } from "../api/types";
import { errorMessage } from "../lib/errors";
import { elapsedSeconds, formatDurationSeconds, formatTimestamp } from "../lib/format";
import { isTerminal, simulationStatusLabel } from "../lib/honesty";
import {
  RUN_TABS,
  parseRunTab,
  parseSignalParam,
  withLine,
  withSignal,
  withTab,
  type RunTabKey,
} from "../lib/runTabs";
import type { SignalLinking } from "../lib/signalLines";
import { parseLineParam } from "../lib/sourceLines";
import { STAGE_LABELS, findStage, groupStages } from "../lib/stages";

export function RunDetailPage({ enterpriseEnabled = false }: { enterpriseEnabled?: boolean }) {
  const { client } = useApi();
  const { runId } = useParams<{ runId: string }>();
  const [params, setParams] = useSearchParams();
  const tab = parseRunTab(params.get("tab"));
  // 行号在这里只做合法性过滤；真正的夹紧需要总行数，由 RtlViewer 完成。
  const requestedLine = parseLineParam(params.get("line"), Number.MAX_SAFE_INTEGER);
  // 信号同理：只接受形如 ``fifo.wr_en`` 的名字，非法值当作未选中。
  const signal = parseSignalParam(params.get("signal"));
  const run = useRun(client, runId);
  const designs = useDesigns(client);
  const [technical, setTechnical] = useState(false);
  const data = run.data;

  if (!runId) {
    return <p className="inline-error">No run id in the URL.</p>;
  }

  if (!data) {
    return (
      <div className="stack">
        <p className="muted">{run.loading ? "Loading run…" : "The run could not be loaded."}</p>
        {run.error ? <p className="inline-error">{errorMessage(run.error)}</p> : null}
        <p className="muted">
          Back to <Link to="/runs">runs</Link>.
        </p>
      </div>
    );
  }

  const duration = elapsedSeconds(data.started_at ?? data.submitted_at, data.finished_at);
  const terminal = isTerminal(data.status);
  // 历史 run 可能只存摘要报告（没有 stages）；按“无阶段级报告”渲染，不能让整页崩溃。
  const storedReport = data.report;
  const report = storedReport && Array.isArray(storedReport.stages) ? storedReport : null;
  const summaryOnly = Boolean(storedReport) && report === null;
  // 续跑报告只含入口阶段及其后：必须在界面上标出来，不能与全量 PASSED 混在一起看。
  const resumed = report?.resumed_from ?? null;
  const groups = report ? groupStages(report.stages) : [];
  const failed = groups.filter((group) => group.final.status !== "PASSED");
  const displayName = designs.data?.items?.find((design) => design.design === data.design)?.display_name || data.design;
  const options = report?.options ?? data.request?.options;
  const optional: StageName[] = ["coverage", "mutation", "formal", "synth", "schematic", "backend"];
  const unexecuted = optional.filter((stage) => !findStage(groups, stage)
    || ["NOT_INSTALLED", "LICENSE_UNAVAILABLE", "UNSUPPORTED"].includes(findStage(groups, stage)!.final.status));
  const wasRequested = (stage: StageName): boolean | null => !options ? null : stage === "formal"
    ? options.formal_tasks.length > 0 : Boolean(options[stage as "coverage" | "mutation" | "synth" | "schematic" | "backend"]);
  const tabCounts: Partial<Record<RunTabKey, number>> = {
    failures: failed.length + data.errors.length, stages: groups.length, artifacts: data.artifact_count,
    activity: data.history.length,
    rtl: report?.rtl_bundle?.files.length ?? (report?.rtl ? 1 : 0),
    evidence: groups.filter((group) => ["visible", "hidden", ...optional].includes(group.stage)).length,
  };

  const setTab = (next: RunTabKey) => {
    setParams(withTab(params, next), { replace: true });
  };

  const setLine = (next: number | null) => {
    setParams(withLine(params, next), { replace: true });
  };

  const setSignal = (next: string | null) => {
    setParams(withSignal(params, next), { replace: true });
  };

  // 波形 → RTL：带着信号名跳到 RTL 页签，由 RtlViewer 做文本匹配（不是失败定位）。
  const linking: SignalLinking = {
    selected: signal,
    onSelect: setSignal,
    onFindInRtl: (name) => setParams(withTab(withSignal(withLine(params, null), name), "rtl"), { replace: true }),
  };

  // 有没有波形是报告里的事实；没有就不在 RTL 页提供回跳按钮。
  const hasWaveform = Boolean(report?.stages.some((stage) => stage.stage === "visible"
    && [stage.simulation, ...(stage.simulation?.additional_suites ?? [])].some((suite) => suite?.waveform != null)));
  const selectFile = (path: string) => {
    const next = withLine(params, null);
    next.set("file", path);
    setParams(next, { replace: true });
  };

  // 画布锚点 → RTL：带上文件与行号；行号为 null 时只选文件。
  const openRtlAt = (path: string, line: number | null) => {
    const next = withTab(withLine(params, line), "rtl");
    next.set("file", path);
    setParams(next, { replace: true });
  };

  return (
    <div className="stack">
      <section className="run-header">
        <div className="row run-header-main">
          <StatusBadge status={data.status} />
          <strong title={data.run_id}>{displayName} · {relativeTime(data.submitted_at)}</strong>
          {report ? (
            <span className="badge badge-muted">{simulationStatusLabel(report.simulation_status)}</span>
          ) : null}
          {data.environment?.backend_type === "external" ? <span className="badge badge-warn">External execution</span> : null}
          {report ? <span className="badge badge-info">{report.verification_package ?? "legacy"}</span> : null}
          {summaryOnly ? (
            <span className="badge badge-muted" title="The stored report has no stage-level results.">
              Summary report only
            </span>
          ) : null}
          {resumed ? (
            <span
              className="badge badge-warn"
              title="Partial report: only the entry stage and later stages ran in this run."
            >
              partial: {resumed.stage}
              {resumed.eda_stages && resumed.eda_stages.length > 0
                ? ` (${resumed.eda_stages.join(", ")})`
                : ""}{" "}
              onward
            </span>
          ) : null}
          <span className="grow" />
          <Link className="button" to={`/runs/new?from=${encodeURIComponent(data.run_id)}`}>
            Clone configuration
          </Link>
          <button type="button" className="button" onClick={run.refresh} disabled={run.loading}>
            {run.loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
        <dl className="run-header-facts">
          <div>
            <dt>Submitted</dt>
            <dd>{formatTimestamp(data.submitted_at)}</dd>
          </div>
          {data.started_at ? <div><dt>Started</dt><dd>{formatTimestamp(data.started_at)}</dd></div> : null}
          {data.finished_at ? <div><dt>Finished</dt><dd>{formatTimestamp(data.finished_at)}</dd></div> : null}
          {duration !== null ? <div><dt>Duration</dt><dd>{formatDurationSeconds(duration)}</dd></div> : null}
          {data.environment?.location ? <div><dt>Execution</dt><dd>{data.environment.location === "builtin-sandbox" ? "Built-in sandbox" : "Restricted host"}</dd></div> : null}
          {data.environment?.resource_profile ? <div><dt>Profile</dt><dd>{data.environment.resource_profile}</dd></div> : null}
          {data.environment?.simulator ? <div><dt>Simulator</dt><dd>{data.environment.simulator}{data.environment.simulator_version ? ` ${data.environment.simulator_version}` : ""}</dd></div> : null}
          {data.environment?.trust_level ? <div><dt>Trust</dt><dd>{data.environment.trust_level}</dd></div> : null}
          <div>
            <dt>Artifacts</dt>
            <dd>{data.artifact_count}</dd>
          </div>
          {resumed ? (
            <div>
              <dt>Resumed from</dt>
              <dd>
                <Link to={`/runs/${encodeURIComponent(resumed.base_run_id)}`} className="mono">
                  {resumed.base_run_id}
                </Link>
                <span className="muted">
                  {" "}· entry {resumed.stage}
                  {resumed.eda_stages && resumed.eda_stages.length > 0
                    ? ` · only ${resumed.eda_stages.join(", ")}`
                    : ""}
                  {resumed.rtl_overridden ? " · RTL replaced" : ""}
                </span>
              </dd>
            </div>
          ) : null}

          <div>
            <dt>Counts</dt>
            <dd className="counts-line">{countsLine(data.counts)}</dd>
          </div>
        </dl>
        {failedRun(data) ? <div className="row failure-summary">
          <button type="button" className="button button-primary" onClick={() => setTab("failures")}>View failure reasons</button>
          <span>{data.reason || "Reason not recorded"}</span>
          {failed.length ? <span className="muted">{failed.map((group) => STAGE_LABELS[group.stage]).join(" · ")}</span> : null}
        </div> : null}
        <details onToggle={(event) => setTechnical(event.currentTarget.open)}><summary>Technical details</summary>
          {technical ? <div className="stack">
            <div className="row"><span className="mono">{data.run_id}</span><CopyButton value={data.run_id} label="Copy id" copiedLabel="Copied" /></div>
            {report?.rtl_bundle?.digest ? <p className="mono">Bundle identity: {report.rtl_bundle.digest}</p> : null}
            {report?.verification_identity?.verification_digest ? <p className="mono">Verification identity: {report.verification_identity.verification_digest}</p> : null}
            {data.report_artifact ? <DownloadButton client={client} runId={data.run_id} artifact={data.report_artifact} label="report JSON" /> : null}
          </div> : null}
        </details>
        {run.error ? <p className="inline-error">{errorMessage(run.error)}</p> : null}
        <nav className="tabs" aria-label="Run sections">
          {RUN_TABS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`tab${tab === item.key ? " tab-active" : ""}`}
              aria-pressed={tab === item.key}
              aria-label={item.label}
              onClick={() => setTab(item.key)}
            >
              {item.label}
              {tabCounts[item.key] !== undefined ? <span className="tab-count">{tabCounts[item.key]}</span> : null}
            </button>
          ))}
        </nav>
      </section>
      {enterpriseEnabled ? <EnterpriseRunPanel key={runId} runId={runId} onRunRefresh={run.refresh} /> : null}

      {tab === "overview" ? (
        <>
          {!terminal ? (
            <Panel title="Progress" hint="Polling stops as soon as the run reaches a terminal status.">
              <p>
                Status is <strong>{data.status}</strong>; elapsed{" "}
                {duration === null ? "not recorded" : formatDurationSeconds(duration)}.
              </p>
              <p className="muted">
                Stage-level progress is not available: the service writes the report once, when the
                run finishes. This page deliberately shows no progress bar and does not guess which
                stage is running.
              </p>
            </Panel>
          ) : null}

          {terminal && report ? (
            <Panel title="Verdict" hint="Only simulation evidence decides pass or fail.">
              <p><strong>{simulationStatusLabel(report.simulation_status)}</strong>: {countsLine(data.counts)}.
                {data.counts?.includes("hidden:") ? " Hidden test content is private." : ""}</p>
              <p className="muted">Not a tape-out sign-off (signoff: false). Optional checks do not replace simulation.</p>
              {report.simulation_status !== "PASSED" ? (
                <p className="verdict-warning">
                  No passing simulation evidence in this report. Formal, synthesis, schematic and
                  backend results do not replace simulation.
                </p>
              ) : (
                <p className="muted">
                  The simulation stage produced a passing results.xml. This is not a tape-out
                  sign-off: the report pins <code>signoff: false</code>.
                </p>
              )}
              {resumed ? (
                <p className="muted">
                  Partial report: this run executed only stages from <strong>{resumed.stage}</strong>{" "}
                  onward and starts from <Link to={`/runs/${encodeURIComponent(resumed.base_run_id)}`}>{resumed.base_run_id}</Link>
                  {resumed.rtl_overridden ? ", with a replaced RTL" : ""}. Stage results and the
                  verdict above come from this run only; the base run keeps its own report.
                </p>
              ) : null}

            </Panel>
          ) : null}

          {terminal && !report ? (
            <Panel title="Verdict">
              {summaryOnly ? (
                <>
                  <p className="muted">
                    This run stored a summary report without stage-level results, so no stage
                    verdict is shown here.
                  </p>
                  <p className="muted">
                    The run is reported exactly as <strong>{data.status}</strong>; simulation
                    evidence is not inferred from the summary.
                  </p>
                </>
              ) : (
                <>
                  <p className="inline-error">This run finished without a report artifact.</p>
                  <p className="muted">
                    Nothing is inferred from the missing report: the run is shown exactly as{" "}
                    <strong>{data.status}</strong>.
                  </p>
                </>
              )}
            </Panel>
          ) : null}

          <section className="isolation-summary">
            <div className="row"><span>Isolation: {data.isolation.effective ?? "not recorded"}</span>
              {data.isolation.unsafe ? <strong className="inline-error">UNSAFE: untrusted RTL ran without a sandbox</strong> : null}
            </div>
            <details><summary>Actual resources for this run</summary>
            {data.environment ? (
              <dl className="kv kv-inline">
                {data.environment.resource_profile ? (
                  <><dt>Profile</dt><dd className="mono">{data.environment.resource_profile}</dd></>
                ) : null}
                {data.environment.cpus !== undefined ? (
                  <><dt>CPUs</dt><dd className="mono">{data.environment.cpus}</dd></>
                ) : null}
                {data.environment.memory_mib !== undefined ? (
                  <><dt>Memory</dt><dd className="mono">{data.environment.memory_mib} MiB</dd></>
                ) : null}
                {data.environment.pids_limit !== undefined ? (
                  <><dt>PIDs</dt><dd className="mono">{data.environment.pids_limit}</dd></>
                ) : null}
                {data.environment.timeout_s !== undefined ? (
                  <><dt>Timeout</dt><dd className="mono">{data.environment.timeout_s}s</dd></>
                ) : null}
                {data.environment.simulator ? (
                  <>
                    <dt>Simulator</dt>
                    <dd className="mono">
                      {data.environment.simulator}
                      {data.environment.simulator_version ? ` ${data.environment.simulator_version}` : " version not recorded"}
                    </dd>
                  </>
                ) : null}
                {data.environment.image_tag ? (
                  <><dt>Image</dt><dd className="mono">{data.environment.image_tag}</dd></>
                ) : null}
                {data.environment.location ? (
                  <>
                    <dt>Location</dt>
                    <dd>{data.environment.location === "builtin-sandbox" ? "builtin sandbox" : "host-restricted"}</dd>
                  </>
                ) : null}
                {data.environment.clamped_by?.length ? (
                  <><dt>Clamped by</dt><dd className="mono">{data.environment.clamped_by.join(", ")}</dd></>
                ) : null}
              </dl>
            ) : (
              <p className="muted">
                Effective resources were not recorded for this run. Current instance defaults are not substituted.
              </p>
            )}
            {data.isolation.reason ? <p className="muted">{data.isolation.reason}</p> : null}
            </details>
          </section>

          <Panel
            title="At a glance"
            hint="Final result per stage. Open Failures or Stages for details."
          >
            {groups.length === 0 ? (
              <p className="muted">
                {summaryOnly
                  ? "The stored summary report has no stage results."
                  : terminal
                    ? "No stage results are stored for this run."
                    : "No stage results are stored for this run yet."}
              </p>
            ) : (
              <ul className="glance">
                {groups.filter((group) => !unexecuted.includes(group.stage)).map((group) => (
                  <li key={group.stage}>
                    <span className="muted">{STAGE_LABELS[group.stage]}</span>
                    <StatusBadge status={group.final.status} />
                    {group.final.reason_code ? (
                      <span className="muted mono">{group.final.reason_code}</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {unexecuted.length ? <details><summary>Unexecuted optional checks ({unexecuted.length})</summary>
              <ul className="plain-list">{unexecuted.map((stage) => <li key={stage}>{STAGE_LABELS[stage]} · {
                wasRequested(stage) === null ? "request not recorded" : wasRequested(stage) ? "requested, not executed" : "not requested"
              }{findStage(groups, stage) ? ` · ${findStage(groups, stage)!.final.status}` : ""}</li>)}</ul>
              <p className="muted">Missing checks are not passing evidence. Base run results are not this run's execution.</p>
            </details> : null}
          </Panel>
        </>
      ) : null}

      {tab === "failures" ? (
        <>
          <Panel
            title="Failed or blocked stages"
            hint="Only stages whose final attempt did not pass; earlier attempts stay under Stages."
          >
            {failed.length === 0 ? (
              <p className="muted">
                {groups.length === 0
                  ? "No stage results are stored for this run."
                  : "Every stage in the stored report passed."}
              </p>
            ) : (
              <ul className="failure-list">
                {failed.map((group) => (
                  <li key={group.stage}>
                    <div className="row">
                      <strong>{STAGE_LABELS[group.stage]}</strong>
                      <StatusBadge status={group.final.status} />
                      <span className="muted">attempt {group.final.attempt}</span>
                      {group.final.reason_code ? (
                        <span className="badge badge-warn">{group.final.reason_code}</span>
                      ) : null}
                    </div>
                    {group.final.artifacts.length > 0 ? (
                      <div className="downloads">
                        {group.final.artifacts.map((ref) => (
                          <DownloadButton
                            key={`${ref.name}@${ref.version}`}
                            client={client}
                            runId={data.run_id}
                            artifact={ref}
                            label={ref.filename}
                          />
                        ))}
                      </div>
                    ) : (
                      <p className="muted">This stage recorded no artifacts.</p>
                    )}
                    <FailureFixLinks
                      client={client}
                      runId={data.run_id}
                      stage={group.final}
                      hasRtl={Boolean(report?.rtl)}
                      bundle={report?.rtl_bundle}
                      onLocateSource={(location) => {
                        const next = withTab(withSignal(withLine(params, location.line), null), "rtl");
                        next.set("file", location.path);
                        setParams(next, { replace: true });
                      }}
                      onOpenRtl={() => setParams(withTab(params, "rtl"), { replace: true })}
                      onLocateSignal={(name) =>
                        setParams(withTab(withSignal(withLine(params, null), name), "rtl"), { replace: true })
                      }
                    />
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel title="Recorded errors" hint="Exactly what the server stored for this run.">
            <ErrorsPanel errors={data.errors} history={[]} />
          </Panel>
        </>
      ) : null}

      {tab === "stages" ? (
        <Panel title="Stage timeline" hint="Final result per stage; earlier attempts are kept as history.">
          <StageTimeline client={client} runId={data.run_id} groups={groups} />
        </Panel>
      ) : null}

      {tab === "canvas" ? (
        <CanvasTab
          runId={data.run_id}
          v2={{
            client,
            run: data,
            onOpenRtl: openRtlAt,
            onOpenEvidence: () => setTab("evidence"),
            onOpenArtifacts: () => setTab("artifacts"),
          }}
        />
      ) : null}

      {tab === "rtl" ? (
        <Panel
          title="RTL source"
          hint="Complete candidate files and versions; legacy reports retain a single reference. Line numbers are file positions; signal text matches are not failure locations."
        >
          {report && report.rtl ? (
            <RtlViewer
              client={client}
              runId={data.run_id}
              artifact={report.rtl}
              bundle={report.rtl_bundle}
              requestedFile={params.get("file")}
              onSelectFile={selectFile}
              requestedLine={requestedLine}
              onSelectLine={setLine}
              signal={signal}
              hasWaveform={hasWaveform}
              onClearSignal={() => setSignal(null)}
              onShowWaveform={(name) =>
                setParams(withTab(withSignal(params, name), "evidence"), { replace: true })
              }
            />
          ) : (
            <p className="muted">
              {report
                ? "This run's report has no RTL artifact."
                : "This run has no stored report yet, so no RTL artifact is addressed."}
            </p>
          )}
        </Panel>
      ) : null}

      {tab === "rtl" && terminal && report?.rtl ? (
        <Panel
          title="Fix and re-run"
          hint="Edit the candidate RTL and start a new run from the design entry; this run's artifacts and evidence stay untouched."
        >
          <RerunPanel key={`${data.run_id}:${report.rtl.checksum}`} client={client} run={data}
            requestedFile={params.get("file")} requestedLine={requestedLine} onSelectFile={selectFile} />
        </Panel>
      ) : null}

      {tab === "evidence" ? (
        report ? (
          <>
            <Panel title="Simulation" hint="Both the visible test and the hidden regression must pass.">
              <SimulationCard
                client={client}
                runId={data.run_id}
                label="Visible simulation"
                group={findStage(groups, "visible")}
                linking={linking}
                autoOpenWave={signal !== null}
              />
              <SimulationCard
                client={client}
                runId={data.run_id}
                label="Hidden regression"
                group={findStage(groups, "hidden")}
                linking={linking}
                autoOpenWave={signal !== null}
              />
            </Panel>

            <Panel title="Requirement scene matrix" hint="Only the archived registration snapshot is used; functional coverage and simulation execution are separate.">
              <p className="muted">Report parameters: {report.parameters ? JSON.stringify(report.parameters) : "legacy / not recorded"}.</p>
              {resumed && !findStage(groups, "visible") ?
                <p className="muted">Public simulation is not_run here; functional coverage is not recorded. Base evidence is not this run's execution.</p> : null}
              <SceneMatrix
                matrix={report.scene_manifest ? report.scene_matrix : null}
                source={report.scene_manifest}
                simulation={findStage(groups, "visible")?.final.simulation}
                mode="archived" client={client} runId={data.run_id}
              />
            </Panel>

            <Panel title="Coverage" hint="Execution and explicit quality policy are separate; missing reports remain unconfirmed.">
              <CoverageCard client={client} runId={data.run_id} group={findStage(groups, "coverage")} />
            </Panel>
            <Panel title="Independent mutation" hint="Registered Golden campaign, fixed denominator; private raw evidence is not exposed.">
              <MutationCard client={client} runId={data.run_id} group={findStage(groups, "mutation")} />
            </Panel>

            <Panel title="Formal" hint="Constraints and depth bound every formal claim.">
              <FormalTable client={client} runId={data.run_id} group={findStage(groups, "formal")} />
            </Panel>

            <Panel title="Synthesis" hint="Cell counts and area come from the Yosys stat report.">
              <SynthCard client={client} runId={data.run_id} group={findStage(groups, "synth")} />
            </Panel>

            <Panel title="Schematic" hint="Rendered from the generated netlist.">
              <SchematicPanel client={client} runId={data.run_id} group={findStage(groups, "schematic")} />
            </Panel>

            <Panel title="Backend (demo)" hint="OpenROAD demo flow; explicitly not a sign-off.">
              <BackendCard client={client} runId={data.run_id} group={findStage(groups, "backend")} />
            </Panel>
          </>
        ) : (
          <Panel title="Evidence">
            <p className="muted">
              This run has no stored report yet, so there is no stage evidence to show.
            </p>
          </Panel>
        )
      ) : null}

      {tab === "artifacts" ? (
        <>
          <Panel title="Artifacts" hint="Every artifact version is downloadable; text previews are capped.">
            <ArtifactTable client={client} runId={data.run_id} artifacts={data.artifacts} />
          </Panel>

          <Panel
            title="Re-run a stage"
            hint="Creates a new run from this one; these artifacts stay untouched and the new report is marked partial."
          >
            <RerunPanel client={client} run={data} />
          </Panel>

          <Panel title="Export" hint="The package type comes from the X-Export-Package response header.">
            <ExportButton client={client} runId={data.run_id} />
          </Panel>
        </>
      ) : null}

      {tab === "activity" ? (
        <>
          <Panel title="Run history" hint="Protocol messages recorded by the service, in order.">
            <ErrorsPanel errors={[]} history={data.history} />
          </Panel>

          <Panel title="Request" hint="The stored request that produced this run.">
            {data.request ? (
              <pre className="code-block">{JSON.stringify(data.request, null, 2)}</pre>
            ) : (
              <p className="muted">
                No request is stored for this run (for example, it was recovered after a restart).
              </p>
            )}
          </Panel>
        </>
      ) : null}
    </div>
  );
}
