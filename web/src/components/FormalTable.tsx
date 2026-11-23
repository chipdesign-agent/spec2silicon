/** 形式证据表：tool_status 不是 OK 时明确写"没有形式结论"，不猜 PASS。 */
import type { ApiClient } from "../api/client";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { EvidenceNote } from "./EvidenceNote";
import { StatusBadge } from "./StatusBadge";

interface FormalTableProps {
  client: ApiClient;
  runId: string;
  group: StageGroup | undefined;
}

export function FormalTable({ client, runId, group }: FormalTableProps) {
  if (!group) {
    return <p className="muted">Formal: not_run — no current-run evidence. Requested tasks, if any, have no conclusion.</p>;
  }
  const eda = group.final.eda;
  if (!eda || eda.kind !== "formal") {
    return (
      <p className="muted">
        Formal stage status {group.final.status}, but no formal evidence is attached.
      </p>
    );
  }

  return (
    <div>
      <EvidenceNote>
        Formal results hold only under the given constraints and depth. They never replace simulation:
        the evidence model pins <code>simulation_pass: false</code> and <code>signoff: false</code>.
        BMC is bounded, prove covers only registered invariants, and cover requires native reachability hits.
        No result from a different parameter configuration is substituted.
      </EvidenceNote>
      <table className="table">
        <thead>
          <tr>
            <th>Task</th>
            <th>Mode</th>
            <th>Depth</th>
            <th>Tool</th>
            <th>Result</th>
            <th>Counts</th>
            <th>Scope and identity</th>
            <th>Artifacts</th>
          </tr>
        </thead>
        <tbody>
          {eda.tasks.map((task) => (
            <tr key={task.task}>
              <td className="mono">{task.task}</td>
              <td className="mono">{task.mode}</td>
              <td>{task.depth}</td>
              <td>
                <StatusBadge status={task.tool_status} />
              </td>
              <td>
                {task.tool_status === "OK" && task.status ? (
                  <StatusBadge status={task.status} />
                ) : (
                  <span className="muted">No formal conclusion (tool unavailable)</span>
                )}
              </td>
              <td className="muted">
                {task.assertions === null ? "assertions n/a" : `assertions ${task.assertions}`}
                {task.covers === null ? "" : ` / covers ${task.covers}`}
              </td>
              <td>
                {task.task_manifest ? (
                  <details>
                    <summary>{task.task_manifest.purpose} · {task.task_manifest.engine}</summary>
                    <p className="mono">{task.task_manifest.verification_package} · {JSON.stringify(task.task_manifest.parameters)}</p>
                    <p>Clocks: {task.task_manifest.clocks.join(", ")}</p>
                    <p>Assumptions (required for this result):</p>
                    <ul>{task.task_manifest.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
                    <p>Registered properties:</p>
                    <ul>{task.task_manifest.properties.map((item) => (
                      <li key={item.name}><code>{item.name}</code> ({item.kind}): {item.scope}</li>
                    ))}</ul>
                    <p>Structure dependencies: {task.task_manifest.structure_dependencies.join(", ") || "none — port / ghost wrapper"}</p>
                    <p>Native cover hits: {task.mode === "cover" ? (task.cover_hits?.join(", ") || "unknown / no archived hits") : "not applicable"}</p>
                    <p className="mono">Bundle: {task.bundle_digest ?? "unknown"}</p>
                    <p className="mono">Specification: {task.specification_digest ?? "unknown"}</p>
                    <p className="mono">Verification: {task.verification_digest ?? "unknown"}</p>
                  </details>
                ) : <span className="muted">legacy / unknown scope; no enhanced evidence inferred</span>}
              </td>
              <td className="downloads">
                <DownloadButton client={client} runId={runId} artifact={task.report} label="report" />
                {task.manifest_artifact ? (
                  <DownloadButton client={client} runId={runId} artifact={task.manifest_artifact} label="task manifest" />
                ) : null}
                {task.assertion_check ? (
                  <DownloadButton client={client} runId={runId} artifact={task.assertion_check} label="native inventory" />
                ) : null}
                {task.status_file ? (
                  <DownloadButton client={client} runId={runId} artifact={task.status_file} label="status" />
                ) : null}
                {task.archive ? (
                  <DownloadButton client={client} runId={runId} artifact={task.archive} label="archive" />
                ) : null}
                {task.engine_logs.map((ref) => (
                  <DownloadButton
                    key={`${ref.name}@${ref.version}`}
                    client={client}
                    runId={runId}
                    artifact={ref}
                    label={ref.filename}
                  />
                ))}
                {task.traces.map((ref) => (
                  <DownloadButton
                    key={`${ref.name}@${ref.version}`}
                    client={client}
                    runId={runId}
                    artifact={ref}
                    label={`trace ${ref.filename}`}
                  />
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        Isolation for formal: {eda.isolation}. Environment artifact:{" "}
        {eda.environment ? "archived" : "not archived"}.
      </p>
    </div>
  );
}
