/**
 * Design Overview：设计属性、当前 Revision、Files 摘要与真实快捷操作。
 *
 * 只展示服务端真实支持的能力：这里只读 head，完整历史在 Revisions 页（keyset 分页）；
 * legacy Canvas 编辑器只认 legacy 草稿，assets 权威的设计不提供该入口。
 *
 * 三个资源独立加载：structure/draft 在 legacy 设计可能 404，不应影响整页渲染。
 */
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import type { IdeDesignClient } from "../api/ideDesigns";
import type { WorkspaceClient } from "../api/workspace";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { ZipImportPanel } from "../components/design/ZipImportPanel";
import { triggerDownload } from "../lib/download";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import { useI18n } from "../i18n/I18nContext";
import "./DesignOverviewPage.css";

interface LegacySource {
  schema: 3;
  top_module?: string;
  entry_file: string;
  files: { path: string; role: string; text: string }[];
  parameters: Record<string, number>;
  design_configuration: { verification_package: string };
}

function legacySource(value: unknown): LegacySource | null {
  if (!value || typeof value !== "object") return null;
  const draft = (value as { draft?: unknown }).draft;
  if (!draft || typeof draft !== "object") return null;
  const d = draft as Partial<LegacySource>;
  return d.schema === 3 && typeof d.entry_file === "string" && Array.isArray(d.files)
    && d.files.every((f) => f && typeof f.path === "string" && typeof f.role === "string" && typeof f.text === "string")
    && typeof d.design_configuration?.verification_package === "string" ? d as LegacySource : null;
}

// Responses can outlive a frontend deployment. Never treat a missing manifest
// field as an empty list or enable writes against an unrecognized draft.
function sourceManifestIssue(value: unknown): string | null {
  if (!value || typeof value !== "object") return "Source draft response is missing.";
  const view = value as Record<string, unknown>;
  const draft = view.draft;
  if (!draft || typeof draft !== "object") return "Source draft manifest is missing.";
  const d = draft as Record<string, unknown>;
  if (d.schema !== 4) return "This source draft uses an unsupported manifest version.";
  const strings = (v: unknown) => Array.isArray(v) && v.every((item) => typeof item === "string");
  const objectList = (v: unknown, keys: string[]) => Array.isArray(v) && v.every((item) =>
    item !== null && typeof item === "object" && keys.every((key) => key in item));
  const config = d.design_configuration;
  const invalid = [
    !objectList(d.files, ["path", "role", "size_bytes", "file_digest"]) && "files",
    !strings(d.compile_order) && "compile_order",
    !objectList(d.constraints, ["name"]) && "constraints",
    !(d.declared_ports === null || objectList(d.declared_ports, ["name", "direction", "width"])) && "declared_ports",
    !(config && typeof config === "object" && typeof (config as Record<string, unknown>).verification_package === "string") && "design_configuration",
    !strings(view.divergent_files) && "divergent_files",
    !(typeof view.source_version === "number" && typeof view.checksum === "string") && "source preconditions",
  ].filter(Boolean);
  return invalid.length ? `The source manifest is incomplete: ${invalid.join(", ")}. Reload or check the service version.` : null;
}

export function DesignOverviewPage({ ide, api, root, canManage, designId }: {
  ide: IdeDesignClient;
  api?: WorkspaceClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const { t, lang } = useI18n();
  const navigate = useNavigate();
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  // 三个资源独立加载：legacy 设计的 structure/draft 会 404，不应影响整页。
  const designLoad = useAbortableLoad((signal) => ide.design(designId, signal), [ide, designId]);
  const sourceLoad = useAbortableLoad((signal) => ide.sourceDraft(designId, signal), [ide, designId]);
  const structureLoad = useAbortableLoad((signal) => ide.structureDraft(designId, signal), [ide, designId]);
  const verification = useAbortableLoad(
    (signal) => api ? api.runs({ design_id: designId, limit: 1, order: "newest" }, signal) : Promise.resolve(null),
    [api, designId],
  );
  const physical = useAbortableLoad(
    (signal) => api ? api.orfsRuns(1, signal, designId) : Promise.resolve(null),
    [api, designId],
  );
  const headId = designLoad.data?.body.head_revision_id ?? null;
  const revision = useAbortableLoad(
    (signal) => headId ? ide.revision(designId, headId, signal) : Promise.resolve(null),
    [ide, designId, headId],
  );
  const action = useAction();
  const key = useOperationKey();

  // 设计元数据是核心：加载失败整页不能渲染。
  if (designLoad.error) {
    return <DesignShell root={root} designId={designId} current="overview" eyebrow="Design" title={t("overview.title")}
      designError={designLoad.error}
      description={t("overview.loadError")}>
      <CapabilityNotice error={designLoad.error} onRetry={designLoad.refresh} capability="Design overview" />
    </DesignShell>;
  }
  if (designLoad.loading && !designLoad.data) {
    return <DesignShell root={root} designId={designId} current="overview" eyebrow="Design" title={t("overview.title")}>
      <p role="status">{t("overview.loading")}</p>
    </DesignShell>;
  }
  const designResource = designLoad.data!;
  const design = designResource.body;
  // Older design projections may not include metadata. Keep the design readable
  // while the API and stored records are being upgraded independently.
  const metadata = design.metadata;
  const legacy = legacySource(sourceLoad.data?.body);
  const legacyResponse = design.schema !== 1 || !design.draft_authority;
  const sourceIssue = sourceLoad.data && !legacy ? sourceManifestIssue(sourceLoad.data.body) : null;
  const source = sourceIssue || legacy || legacyResponse ? null : sourceLoad.data;
  const structure = structureLoad.data;
  const draft = source?.body.draft;
  const builder = metadata?.template_source?.startsWith("builder:") && draft;
  const managed = builder && builder.design_configuration.verification_package === "legacy";
  const ppaRun = physical.data?.find(run => run.revisionId === headId);
  const head = revision.data;
  const oldHead = head && "revision" in head
    ? (head as unknown as { revision: { seq: number; design_revision_id: string; snapshot_hash: string;
      parent_revision_id: string | null; message: string; created_by: string; created_at: string; file_count: number } }).revision
    : null;
  const draftsLoading = sourceLoad.loading || structureLoad.loading;
  const stale = action.error instanceof ApiError && (action.error.status === 412 || action.error.status === 409);

  function reload(note: string) {
    key.clear();
    setStatus(note);
    designLoad.refresh();
    sourceLoad.refresh();
    structureLoad.refresh();
    revision.refresh();
  }

  function commit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!source || !structure) return;
    const verify = managed && (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "verify";
    const body = {
      schema: 1 as const,
      source: { version: source.body.source_version, checksum: source.body.checksum },
      structure: { version: structure.body.structure_version, checksum: structure.body.checksum },
      message,
    };
    void action.perform(() => ide.commit(designId, body, key.get(JSON.stringify(body))), (result) => {
      if (verify) {
        navigate(base + "/verify");
        return;
      }
      setMessage("");
      reload(result.body.created
        ? `Committed revision ${result.body.revision.seq}.`
        : `Revision ${result.body.revision.seq} already existed for this content; nothing new was created.`);
    });
  }

  function exportHead() {
    if (!headId) return;
    void action.perform(() => ide.exportRevision(designId, headId), (file) => {
      triggerDownload(file.blob, file.filename);
      setStatus(`Exported ${file.filename}.`);
    });
  }

  function setDesignStatus(next: "active" | "archived") {
    const etag = designResource.etag;
    if (!etag) {
      setStatus("The design response carried no ETag, so its status cannot be changed safely.");
      return;
    }
    void action.perform(() => ide.patchDesign(designId, { schema: 1, status: next }, etag), () => {
      reload(next === "archived" ? "Design archived." : "Design restored.");
    });
  }

  const base = `${root}/designs/${encodeURIComponent(designId)}`;
  const revisionId = oldHead?.design_revision_id ?? head?.revision_id;
  const revisionSeq = oldHead?.seq ?? head?.seq;
  const revisionHash = oldHead?.snapshot_hash ?? head?.snapshot_hash;
  const files = draft?.files ?? legacy?.files.map((file) => ({ path: file.path, role: file.role, size_bytes: null }));
  const canvasLabel = t("overview.openCanvas");

  return <DesignShell root={root} designId={designId} current="overview"
    eyebrow={t("overview.eyebrow")} title={design.display_name || design.design_key} compact
    actions={<div className="overview-actions">
      <Link className="button button-primary" to={`${base}/canvas`}>{canvasLabel}</Link>
      <Link className="button" to={`${base}/files`}>Files</Link>
      <button type="button" className="button" onClick={exportHead} disabled={legacyResponse || !headId || action.busy}>Export ZIP</button>
    </div>}>
    <div className="design-overview">
      {builder && <div className="overview-actions">
        <strong>{builder.top_module} · {builder.design_configuration.verification_package}</strong>
        {Object.entries(builder.parameters).map(([name,value]) => <code key={name}>{name}={value}</code>)}
        {headId ? <>
          {managed && <Link className="button" to={base + "/verify"}>{lang === "zh" ? "验证版本" : "Verify revision"}</Link>}
          <Link className="button" to={base + "/implementation"}>{lang === "zh" ? "综合与物理实现" : "Synthesis & layout"}</Link>
          <Link className="button" to={base + "/reports"}>{lang === "zh" ? "查看报告" : "Reports"}</Link>
          {ppaRun && <Link className="button" to={base + "/implementation?copilot=1&run=" + encodeURIComponent(ppaRun.runId)}>PPA · AI Copilot</Link>}
        </> : <a href="#commit-design">{lang === "zh" ? "提交首个版本" : "Commit first revision"}</a>}
      </div>}
      <CapabilityNotice error={action.error} capability="Design action" />
      {status ? <p role="status" className="overview-notice">{status}</p> : null}
      {legacyResponse ? <p className="overview-notice" role="status">Legacy design · read only</p> : null}
      {legacy?.top_module && legacy.top_module !== design.top_module ? <p className="inline-error" role="alert">
        Draft top module <code>{legacy.top_module}</code> differs from registry top <code>{design.top_module}</code>.
      </p> : null}
      {stale ? <div className="overview-notice" role="alert">Design or drafts changed. <button className="button" type="button" onClick={() => reload("")}>Reload</button></div> : null}

      <div className="overview-grid">
        <section className="overview-panel">
          <header><h2>Design</h2><span className={`overview-status ${design.status === "active" ? "is-active" : ""}`}>{design.status}</span></header>
          <dl>
            <dt>Top module</dt><dd><code>{design.top_module}</code></dd>
            <dt>Design key</dt><dd><code>{design.design_key}</code></dd>
            <dt>Entry file</dt><dd><code>{draft?.entry_file ?? legacy?.entry_file ?? "—"}</code></dd>
            <dt>Category</dt><dd>{metadata?.category || "—"}</dd>
            <dt>Updated</dt><dd>{new Date(design.updated_at).toLocaleString()}</dd>
          </dl>
        </section>
        <section className="overview-panel">
          <header><h2>Current revision</h2><Link to={`${base}/revisions`}>History →</Link></header>
          <CapabilityNotice error={revision.error} onRetry={revision.refresh} capability="Revision" />
          {!headId ? <p className="overview-empty">No committed revision</p> : revision.loading && !head ? <p role="status">Loading revision…</p> : null}
          {headId ? <dl>
            <dt>Revision</dt><dd>{revisionSeq != null ? `r${revisionSeq}` : "—"}</dd>
            <dt>Message</dt><dd>{oldHead?.message || head?.message || "—"}</dd>
            <dt>Created</dt><dd>{oldHead?.created_at || head?.created_at ? new Date((oldHead?.created_at || head?.created_at)!).toLocaleString() : "—"}</dd>
            <dt>Author</dt><dd>{oldHead?.created_by ?? head?.created_by ?? "—"}</dd>
            <dt>Revision ID</dt><dd><code>{revisionId ?? headId}</code></dd>
          </dl> : null}
          {revisionHash ? <details className="overview-details"><summary>Revision integrity</summary>
            <dl><dt>Snapshot hash</dt><dd><code>{revisionHash}</code></dd>
              <dt>Parent</dt><dd><code>{oldHead?.parent_revision_id ?? head?.parent_revision_id ?? "—"}</code></dd></dl>
          </details> : null}
        </section>
      </div>

      {api ? <section className="overview-panel">
        <header><h2>Latest runs</h2><Link to={`${base}/runs`}>Run history →</Link></header>
        <CapabilityNotice error={verification.error} onRetry={verification.refresh} capability="Verification runs" />
        <CapabilityNotice error={physical.error} onRetry={physical.refresh} capability="Physical runs" />
        <div className="overview-table-wrap"><table className="overview-table">
          <thead><tr><th>Flow</th><th>Run</th><th>State</th><th>Submitted</th></tr></thead>
          <tbody>
            <tr><td>Verification</td><td>{verification.data?.items[0] ?
              <Link to={`${root}/runs/${encodeURIComponent(verification.data.items[0].run_id)}?${new URLSearchParams({ design: designId })}`}>
                {verification.data.items[0].run_id}</Link> : verification.loading ? "Loading…" : verification.error ? "Unavailable" : "—"}</td>
              <td>{verification.data?.items[0]?.state ?? "—"}</td>
              <td>{verification.data?.items[0] ? new Date(verification.data.items[0].created_at).toLocaleString() : "—"}</td></tr>
            <tr><td>Physical design</td><td>{physical.data?.[0] ?
              <Link to={`${base}/implementation?run=${encodeURIComponent(physical.data[0].runId)}`}>{physical.data[0].runId}</Link>
              : physical.loading ? "Loading…" : physical.error ? "Unavailable" : "—"}</td>
              <td>{physical.data?.[0]?.status ?? "—"}</td>
              <td>{physical.data?.[0]?.createdAt ? new Date(physical.data[0].createdAt).toLocaleString() : "—"}</td></tr>
          </tbody>
        </table></div>
      </section> : null}
      <section className="overview-panel">
        <header><h2>Source files</h2><div className="overview-actions">
          {source ? <span className="overview-caption">Source v{source.body.source_version}{structure ? ` · Structure v${structure.body.structure_version}` : ""}</span> : null}
          <Link to={`${base}/files`}>Open files →</Link>
        </div></header>
        {sourceLoad.error ? <CapabilityNotice error={sourceLoad.error} onRetry={sourceLoad.refresh} capability="Source draft" /> : null}
        {sourceIssue ? <div className="overview-notice" role="alert">{sourceIssue} <button className="button" type="button" onClick={sourceLoad.refresh}>Reload</button></div> : null}
        {structureLoad.error && !legacyResponse && !legacy ? <CapabilityNotice error={structureLoad.error} onRetry={structureLoad.refresh} capability="Structure draft" /> : null}
        {draftsLoading && !files ? <p role="status">Loading source files…</p> : null}
        {source && source.body.divergent_files.length ? <p className="inline-error" role="alert">
          Generated files differ: {source.body.divergent_files.join(", ")}
        </p> : null}
        {files?.length ? <div className="overview-table-wrap"><table className="overview-table">
          <thead><tr><th>Path</th><th>Role</th><th>Size</th></tr></thead>
          <tbody>{files.map((file) => <tr key={file.path}><td><code>{file.path}</code></td><td>{file.role}</td>
            <td>{file.size_bytes == null ? "—" : `${file.size_bytes.toLocaleString()} B`}</td></tr>)}</tbody>
        </table></div> : files ? <p className="overview-empty">No source files</p> : null}
        {draft ? <details className="overview-details"><summary>Source configuration</summary>
          <dl>
            <dt>Compile order</dt><dd>{draft.compile_order.join(" → ") || "—"}</dd>
            <dt>Include directories</dt><dd>{draft.include_dirs.join(", ") || "—"}</dd>
            <dt>Parameters</dt><dd><code>{JSON.stringify(draft.parameters)}</code></dd>
            <dt>Ports</dt><dd>{draft.declared_ports === null ? "Not declared" : draft.declared_ports.map((p) => `${p.name} ${p.direction} [${p.width}]`).join(", ") || "—"}</dd>
            <dt>Constraints</dt><dd>{draft.constraints.map((c) => c.name).join(", ") || "—"}</dd>
            <dt>Verification package</dt><dd>{draft.design_configuration.verification_package || "—"}</dd>
            <dt>Source checksum</dt><dd><code>{source?.body.checksum}</code></dd>
            <dt>Structure checksum</dt><dd><code>{structure?.body.checksum ?? "—"}</code></dd>
          </dl>
        </details> : legacy ? <details className="overview-details"><summary>Legacy configuration</summary>
          <dl><dt>Parameters</dt><dd><code>{JSON.stringify(legacy.parameters ?? {})}</code></dd>
            <dt>Verification package</dt><dd>{legacy.design_configuration.verification_package}</dd></dl>
        </details> : null}
      </section>
      <section className="overview-panel">
        <header><h2>Design actions</h2></header>
        {!canManage ? <p className="overview-caption" role="status">{t("overview.readonly")}</p> : null}
        <details className="overview-details" id="commit-design" open={builder && !headId ? true : undefined}><summary>Commit revision</summary>
          <form className="overview-commit" onSubmit={commit}>
            <label>Revision message <input value={message} maxLength={500} disabled={!canManage || action.busy || !source || !structure}
              onChange={(event) => setMessage(event.target.value)} /></label>
            <button className="button button-primary" disabled={!canManage || action.busy || !source || !structure}>{t("overview.commit")}</button>
            {managed && <button className="button" type="submit" value="verify" disabled={!canManage || action.busy || !source || !structure}>
              {lang === "zh" ? "提交并进入验证预检" : "Commit & open verification"}
            </button>}
          </form>
          {(!source || !structure) ? <p className="overview-caption">Source and structure drafts are required to commit.</p> : null}
        </details>
        <details className="overview-details"><summary>Design management</summary>
          <dl><dt>Design ID</dt><dd><code>{design.design_id}</code></dd>
            <dt>Draft authority</dt><dd>{design.draft_authority || "Legacy"}</dd>
            <dt>Metadata version</dt><dd>{design.metadata_version ?? "—"}</dd>
            <dt>Tags</dt><dd>{Array.isArray(metadata?.tags) ? metadata.tags.join(", ") || "—" : "—"}</dd>
            <dt>Template</dt><dd>{metadata?.template_source || "—"}</dd>
            <dt>Created by</dt><dd>{design.created_by} · {new Date(design.created_at).toLocaleString()}</dd>
          </dl>
          <button type="button" className="button" onClick={() => setDesignStatus(design.status === "active" ? "archived" : "active")}
            disabled={legacyResponse || !canManage || action.busy}>
            {design.status === "active" ? t("overview.archive") : t("overview.restore")}
          </button>
        </details>
        {canManage && !legacyResponse ? <details className="overview-details"><summary>Import ZIP</summary>
          <ZipImportPanel ide={ide} designId={design.design_id} disabled={!canManage}
            onApplied={() => reload("ZIP import applied to the source draft.")} />
        </details> : null}
      </section>
    </div>
  </DesignShell>;
}
