/** 综合证据：面积与 cell 数只来自工具报告，签名线固定 signoff: false。 */
import type { ApiClient } from "../api/client";
import { formatCount } from "../lib/format";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";
import { EvidenceNote } from "./EvidenceNote";
import { StatusBadge } from "./StatusBadge";

interface SynthCardProps {
  client: ApiClient;
  runId: string;
  group: StageGroup | undefined;
}

export function SynthCard({ client, runId, group }: SynthCardProps) {
  if (!group) {
    return <p className="muted">Synthesis was not requested for this run.</p>;
  }
  const eda = group.final.eda;
  if (!eda || eda.kind !== "synth") {
    return (
      <p className="muted">
        Synthesis stage status {group.final.status}, but no synthesis evidence is attached.
      </p>
    );
  }

  const entries = Object.entries(eda.cell_types).sort((left, right) => right[1] - left[1]);
  const max = entries.reduce((peak, [, count]) => Math.max(peak, count), 0);

  return (
    <div>
      <div className="row">
        <StatusBadge status={eda.tool_status} />
        <span className="badge badge-muted">signoff: false</span>
        <span className="muted">
          {eda.tool} · top {eda.top} · isolation {eda.isolation}
        </span>
      </div>
      <dl className="kv">
        <dt>Cells</dt>
        <dd>{eda.cells === null ? "n/a" : eda.cells}</dd>
        <dt>Area</dt>
        <dd>
          {eda.area === null ? "n/a" : `${eda.area}`}{" "}
          <span className="muted">{eda.area_unit ?? ""}</span>
        </dd>
      </dl>
      {entries.length > 0 ? (
        <table className="table table-compact">
          <thead>
            <tr>
              <th>Cell type</th>
              <th>Count</th>
              <th aria-hidden="true" />
            </tr>
          </thead>
          <tbody>
            {entries.map(([name, count]) => (
              <tr key={name}>
                <td className="mono">{name}</td>
                <td>{count}</td>
                <td>
                  <div className="bar" aria-hidden="true">
                    <div
                      className="bar-fill"
                      style={{ width: `${max === 0 ? 0 : (100 * count) / max}%` }}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="muted">No per-cell breakdown in this report.</p>
      )}
      <div className="downloads">
        <DownloadButton client={client} runId={runId} artifact={eda.report} label="synth report" />
        {eda.netlist ? (
          <DownloadButton client={client} runId={runId} artifact={eda.netlist} label="JSON netlist" />
        ) : null}
        {eda.netlist_verilog ? (
          <DownloadButton client={client} runId={runId} artifact={eda.netlist_verilog} label="Verilog netlist" />
        ) : null}
        {eda.liberty ? (
          <DownloadButton client={client} runId={runId} artifact={eda.liberty} label="liberty" />
        ) : null}
      </div>
      <section aria-label="CDC/RDC structure scope">
        <h3>CDC/RDC structure scope</h3>
        {eda.cdc_rdc ? (
          <div>
            <p>{eda.cdc_rdc.status} · {eda.cdc_rdc.adapter ?? "no registered adapter"} · signoff: false</p>
            <p className="mono">{eda.cdc_rdc.verification_package} · {JSON.stringify(eda.cdc_rdc.parameters)}</p>
            <p className="mono">Bundle: {eda.cdc_rdc.bundle_digest ?? "unknown"}</p>
            <p>Domains: {eda.cdc_rdc.domains.join(", ") || "unknown"}</p>
            {eda.cdc_rdc.reason_code ? <p className="mono">{eda.cdc_rdc.reason_code}</p> : null}
            <ul>{eda.cdc_rdc.checks.map((check) => (
              <li key={check.id}><code>{check.id}</code>: {check.matched ? "structure matched" : "connection mismatch"} — {check.scope}</li>
            ))}</ul>
            <ul>{eda.cdc_rdc.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
            <div className="downloads">
              {eda.cdc_rdc.report ? <DownloadButton client={client} runId={runId} artifact={eda.cdc_rdc.report} label="CDC/RDC scope report" /> : null}
              {eda.cdc_rdc.execution ? <DownloadButton client={client} runId={runId} artifact={eda.cdc_rdc.execution} label="source execution" /> : null}
            </div>
          </div>
        ) : <p className="muted">legacy / not_run — no CDC/RDC structure evidence.</p>}
        <EvidenceNote>
          CHECKED means only the registered digital netlist connections matched. It is not CDC PASS
          or physical sign-off, and does not prove metastability, MTBF, recovery/removal timing,
          or analog reset release safety. Single-domain reset does not guarantee preservation of old data.
        </EvidenceNote>
      </section>
      <EvidenceNote>
        {formatCount(eda.cells, "cells")} come from the Yosys stat report. This is not a sign-off
        result.
      </EvidenceNote>
    </div>
  );
}
