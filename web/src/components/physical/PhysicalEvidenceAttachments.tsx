import { useEffect, useState, type FormEvent } from "react";
import type { PhysicalAttachment, PhysicalEvidenceCategory, PhysicalEvidenceSource } from "../../api/physicalRisk";
import type { WorkspaceClient } from "../../api/workspace";
import { useT } from "../../i18n/I18nContext";

export function PhysicalEvidenceAttachments({ api, designId, runId }: {
  api: WorkspaceClient; designId: string; runId: string;
}) {
  const t = useT();
  const [items, setItems] = useState<PhysicalAttachment[]>([]);
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<PhysicalEvidenceCategory>("thermal");
  const [source, setSource] = useState<PhysicalEvidenceSource>("tool_estimate");
  const [conditions, setConditions] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const labels = { thermal: t("physical.risk.thermal"), ir_em: t("physical.risk.reliability"), yield: t("physical.risk.yield") };
  const sources = { tool_estimate: t("physical.evidence.estimate"), silicon_measurement: t("physical.evidence.measurement"),
    foundry_report: t("physical.evidence.foundry") };

  useEffect(() => {
    const controller = new AbortController();
    setItems([]); setError(null); setOpen(false); setFile(null); setBusy(false);
    if (runId) api.physicalAttachments(designId, runId, controller.signal).then((list) => {
      if (!controller.signal.aborted) setItems(list);
    }).catch((err: unknown) => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : String(err)); });
    return () => controller.abort();
  }, [api, designId, runId]);

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    if (!/\.(txt|rpt|csv|json|pdf|png|jpe?g)$/i.test(file.name) || file.size < 1 || file.size > 12 * 1024 * 1024) {
      setError(t("physical.evidence.invalid")); return;
    }
    setBusy(true); setError(null);
    try {
      const item = await api.uploadPhysicalAttachment(designId, runId, file, category, source, conditions);
      setItems((previous) => [item, ...previous]); setOpen(false); setFile(null); setConditions("");
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  async function save(item: PhysicalAttachment) {
    setError(null);
    try {
      const result = await api.downloadPhysicalAttachment(designId, runId, item.id, item.filename);
      const url = URL.createObjectURL(result.blob);
      const link = document.createElement("a"); link.href = url; link.download = item.filename; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  }

  if (!runId) return null;
  return <section className="physical-evidence">
    <header><strong>{t("physical.evidence.title")}</strong><span className="muted">{items.length}</span>
      <button type="button" className="button small" onClick={() => setOpen(!open)}>{t("physical.evidence.add")}</button></header>
    {error ? <p role="alert" className="inline-error">{error}</p> : null}
    {open ? <form className="physical-evidence-form" onSubmit={upload}>
      <label>{t("physical.evidence.category")}<select value={category} onChange={(e) => setCategory(e.target.value as PhysicalEvidenceCategory)}>
        {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>{t("physical.evidence.source")}<select value={source} onChange={(e) => setSource(e.target.value as PhysicalEvidenceSource)}>
        {Object.entries(sources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label className="physical-evidence-wide">{t("physical.evidence.conditions")}
        <input value={conditions} maxLength={500} onChange={(e) => setConditions(e.target.value)} placeholder="PVT, workload, package…" /></label>
      <label className="physical-evidence-wide">{t("physical.evidence.add")}
        <input type="file" accept=".txt,.rpt,.csv,.json,.pdf,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
      <small className="muted physical-evidence-wide">{t("physical.evidence.hint")}</small>
      <div className="physical-evidence-wide physical-evidence-actions">
        <button type="submit" className="button button-primary" disabled={!file || busy}>{t("physical.evidence.save")}</button>
        <button type="button" className="button" disabled={busy} onClick={() => { setOpen(false); setFile(null); }}>{t("physical.evidence.cancel")}</button>
      </div>
    </form> : null}
    {items.length === 0 ? <p className="muted">{t("physical.evidence.empty")}</p> : <ul className="physical-evidence-list">
      {items.map((item) => <li key={item.id}><div><strong>{item.filename}</strong>
        <small className="muted">{labels[item.category]} · {sources[item.source]} · {(item.size_bytes / 1024).toFixed(1)} KiB</small>
        {item.conditions ? <small className="muted">{item.conditions}</small> : null}
        <small className="muted" title={item.checksum}>{new Date(item.created_at).toLocaleString()} · v{item.version}</small>
      </div><button type="button" className="button small" onClick={() => void save(item)}>{t("physical.evidence.download")}</button></li>)}
    </ul>}
  </section>;
}
