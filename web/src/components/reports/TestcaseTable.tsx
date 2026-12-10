import { useMemo, useState } from "react";
import type { TestcaseReport } from "../../lib/reportEvidence";

export function TestcaseTable({ report, text }: { report: TestcaseReport; text: string }) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const filtered = useMemo(() => report.cases.filter((item) => (!status || item.status === status)
    && `${item.suite} ${item.name} ${item.classname} ${item.detail}`.toLowerCase().includes(query.toLowerCase())), [report, query, status]);
  return <section className="stack" aria-label="Parsed testcases">
    <h4>Testcases from results.xml</h4>
    <p>Parsed {report.counts.tests} cases · {report.counts.failures} failures/errors · {report.counts.skipped} skipped.</p>
    {!report.consistent ? <p role="alert">Evidence mismatch: XML declarations, testcase rows and pinned manifest counts do not agree. No verified testcase conclusion is shown.</p> : <p>XML testcase counts match the pinned manifest. This view does not redefine the run verdict.</p>}
    <details><summary>Raw results.xml</summary><pre aria-label="results.xml evidence" className="xml-evidence">{text}</pre></details>
    {report.consistent ? <><div className="row wrap"><label>Search testcases <input value={query} onChange={(e) => { setQuery(e.target.value); setPage(0); }} /></label>
      <label>Testcase status <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }}><option value="">All statuses</option>
        {["PASSED", "FAILED", "ERROR", "SKIPPED"].map((value) => <option key={value}>{value}</option>)}</select></label></div>
      <p role="status">Showing {Math.min(50, Math.max(0, filtered.length - page * 50))} of {filtered.length} parsed cases · local page {page + 1}</p>
      <div className="table-scroll"><table className="data-table"><caption>Checksum-verified XML testcases</caption>
        <thead><tr><th>Suite / Class</th><th>Testcase</th><th>Status</th><th>Time (s)</th><th>Diagnostic</th></tr></thead>
        <tbody>{filtered.slice(page * 50, page * 50 + 50).map((item, index) => <tr key={`${page}:${index}`}>
          <td>{item.suite}<small>{item.classname}</small></td><td>{item.name}</td><td>{item.status}</td><td>{item.seconds ?? "Not published"}</td>
          <td>{item.detail ? <details><summary>Diagnostic</summary><pre>{item.detail}</pre></details> : "None"}</td></tr>)}</tbody></table></div>
      {!filtered.length ? <p>No matching testcases.</p> : null}
      <div className="row"><button type="button" disabled={page === 0} onClick={() => setPage((v) => v - 1)}>Previous cases</button>
        <button type="button" disabled={(page + 1) * 50 >= filtered.length} onClick={() => setPage((v) => v + 1)}>Next cases</button></div></> : null}
    <p className="muted">Assertion-level results and failure-to-waveform time anchors are not published. Testcase diagnostics are untrusted text, not RTL source locations.</p>
  </section>;
}
