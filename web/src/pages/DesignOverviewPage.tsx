/**
 * Design Overview：设计属性、当前 Revision、Files 摘要与真实快捷操作。
 *
 * 只展示服务端真实支持的能力：这里只读 head，完整历史在 Revisions 页（keyset 分页）；
 * legacy Canvas 编辑器只认 legacy 草稿，assets 权威的设计不提供该入口。
 *
 * 三个资源独立加载：structure/draft 在 legacy 设计可能 404，不应影响整页渲染。
 */
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type { IdeDesignClient } from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { ZipImportPanel } from "../components/design/ZipImportPanel";
import { triggerDownload } from "../lib/download";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import { useT } from "../i18n/I18nContext";

export function DesignOverviewPage({ ide, root, canManage, designId }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const t = useT();
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  // 三个资源独立加载：legacy 设计的 structure/draft 会 404，不应影响整页。
  const designLoad = useAbortableLoad((signal) => ide.design(designId, signal), [ide, designId]);
  const sourceLoad = useAbortableLoad((signal) => ide.sourceDraft(designId, signal), [ide, designId]);
  const structureLoad = useAbortableLoad((signal) => ide.structureDraft(designId, signal), [ide, designId]);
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
  const source = sourceLoad.data;
  const structure = structureLoad.data;
  const draft = source?.body.draft;
  const head = revision.data;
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
    const body = {
      schema: 1 as const,
      source: { version: source.body.source_version, checksum: source.body.checksum },
      structure: { version: structure.body.structure_version, checksum: structure.body.checksum },
      message,
    };
    void action.perform(() => ide.commit(designId, body, key.get(JSON.stringify(body))), (result) => {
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

  return <DesignShell root={root} designId={designId} current="overview"
    eyebrow={t("overview.eyebrow")} title={design.display_name || design.design_key}
    description={design.metadata.description || t("overview.noDescription")}
    context={<>key <code>{design.design_key}</code> · top module <code>{design.top_module}</code> ·
      {" "}draft authority {design.draft_authority} ·
      {" "}head revision {headId ? <code>{headId}</code> : "none committed"}</>}>
    <CapabilityNotice error={action.error} capability="Design action" />
    {stale ? <p role="alert">This design or its drafts changed since they were read. Reload and retry.</p> : null}
    <p role="status">{status}</p>

    <section className="panel stack" aria-labelledby="design-attributes">
      <h2 id="design-attributes">{t("overview.attributes")}</h2>
      <dl>
        <dt>Design key</dt><dd><code>{design.design_key}</code></dd>
        <dt>Design ID</dt><dd><code>{design.design_id}</code></dd>
        <dt>Top module</dt><dd><code>{design.top_module}</code></dd>
        <dt>Status</dt><dd>{design.status}</dd>
        <dt>Draft authority</dt><dd>{design.draft_authority}</dd>
        <dt>Metadata version</dt><dd>{design.metadata_version}</dd>
        <dt>Category</dt><dd>{design.metadata.category || "none"}</dd>
        <dt>Tags</dt><dd>{design.metadata.tags.join(", ") || "none"}</dd>
        <dt>Template source</dt><dd>{design.metadata.template_source ?? "none"}</dd>
        <dt>Created by</dt><dd>{design.created_by} · {new Date(design.created_at).toLocaleString()}</dd>
        <dt>Updated</dt><dd>{new Date(design.updated_at).toLocaleString()}</dd>
      </dl>
    </section>

    <section className="panel stack" aria-labelledby="design-revision">
      <h2 id="design-revision">{t("overview.currentRevision")}</h2>
      <CapabilityNotice error={revision.error} onRetry={revision.refresh} capability="Revision" />
      {!headId ? <p>{t("overview.noRevision")}</p> : null}
      {revision.loading && headId && !head ? <p role="status">{t("overview.loadingRevision")}</p> : null}
      {head ? <dl>
        <dt>Sequence</dt><dd>{head.seq}</dd>
        <dt>Revision ID</dt><dd><code>{head.revision_id}</code></dd>
        <dt>Snapshot hash</dt><dd><code>{head.snapshot_hash}</code></dd>
        <dt>Identity schema</dt><dd>{head.identity_schema}</dd>
        <dt>Parent revision</dt><dd>{head.parent_revision_id ?? "none"}</dd>
        <dt>Message</dt><dd>{head.message || "none"}</dd>
        <dt>Created by</dt><dd>{head.created_by} · {new Date(head.created_at).toLocaleString()}</dd>
        <dt>Files in this revision</dt><dd>{head.source.files.length}</dd>
      </dl> : null}
      <p className="muted">{t("overview.revisionNote")}{" "}
        <Link to={`${root}/designs/${encodeURIComponent(designId)}/revisions`}>{t("overview.openHistory")}</Link>
        {" "}</p>
    </section>

    <section className="panel stack" aria-labelledby="design-files">
      <h2 id="design-files">{t("overview.filesTitle")}</h2>
      {sourceLoad.error ? <CapabilityNotice error={sourceLoad.error} onRetry={sourceLoad.refresh} capability="Source draft" /> : null}
      {structureLoad.error ? <CapabilityNotice error={structureLoad.error} onRetry={structureLoad.refresh} capability="Structure draft" /> : null}
      {draftsLoading ? <p role="status">{t("overview.loadingDrafts")}</p> : null}
      {source ? (() => {
        const d = source.body.draft;
        return <dl>
          <dt>Source draft version</dt><dd>{source.body.source_version} · <code>{source.body.checksum}</code></dd>
          <dt>Structure draft version</dt><dd>{structure ? `${structure.body.structure_version} · ${structure.body.checksum}` : "not available"}</dd>
          <dt>Entry file</dt><dd>{d.entry_file ?? "none"}</dd>
          <dt>Compile order</dt><dd>{d.compile_order.join(" → ") || "none"}</dd>
          <dt>Verification package</dt><dd>{d.design_configuration.verification_package}</dd>
          <dt>Parameters</dt><dd><code>{JSON.stringify(d.parameters)}</code></dd>
          <dt>Declared ports</dt><dd>{d.declared_ports === null ? "not declared" : d.declared_ports.map((port) => `${port.name}:${port.direction}[${port.width}]`).join(", ")}</dd>
          <dt>Constraints</dt><dd>{d.constraints.map((item) => item.name).join(", ") || "none"}</dd>
        </dl>;
      })() : null}
      {source && source.body.divergent_files.length ? <p role="alert">
        These generated files no longer match their generation mapping: {source.body.divergent_files.join(", ")}.
      </p> : null}
      {draft && !draft.files.length ? <p>{t("overview.noFiles")}</p> : null}
      {draft && draft.files.length ? <table>
        <thead><tr><th>Path</th><th>Role</th><th>Size</th><th>Digest</th></tr></thead>
        <tbody>{draft.files.map((file) => <tr key={file.path}>
          <td><code>{file.path}</code></td>
          <td>{file.role}</td>
          <td>{file.size_bytes}</td>
          <td><code>{file.file_digest}</code></td>
        </tr>)}</tbody>
      </table> : null}
      <p className="muted">{t("overview.filesNote")}{" "}
        <Link to={`${root}/designs/${encodeURIComponent(designId)}/files`}>{t("overview.openEditor")}</Link>
        {" "}</p>
    </section>

    <section className="panel stack" aria-labelledby="design-actions">
      <h2 id="design-actions">{t("overview.actions")}</h2>
      {!canManage ? <p role="status">{t("overview.readonly")}</p> : null}
      <form className="stack" onSubmit={commit}>
        <label>Revision message <input value={message} maxLength={500} disabled={!canManage || action.busy || !source || !structure}
          onChange={(event) => setMessage(event.target.value)} /></label>
        <button disabled={!canManage || action.busy || !source || !structure}>{t("overview.commit")}</button>
      </form>
      {(!source || !structure) ? <p className="muted">Commit is unavailable: {(!source ? "source draft" : "") + (!source && !structure ? " and " : "") + (!structure ? "structure draft" : "")} could not be loaded.</p> : null}
      <button type="button" className="button" onClick={exportHead} disabled={!headId || action.busy}>
        {t("overview.export")}
      </button>
      <button type="button" className="button" onClick={() => setDesignStatus(design.status === "active" ? "archived" : "active")}
        disabled={!canManage || action.busy}>
        {design.status === "active" ? t("overview.archive") : t("overview.restore")}
      </button>
      {design.draft_authority === "legacy"
        ? <p><Link to={`${root}/designs/${encodeURIComponent(design.design_id)}/canvas`}>{t("overview.openLegacyCanvas")}</Link></p>
        : <p><Link to={`${root}/designs/${encodeURIComponent(design.design_id)}/canvas`}>{t("overview.openCanvas")}</Link>{" "}
          <span className="muted">(edit the versioned rtl-structure@1 draft).</span></p>}
    </section>

    {canManage ? <ZipImportPanel ide={ide} designId={design.design_id} disabled={!canManage}
      onApplied={() => reload("ZIP import applied to the source draft.")} /> : null}
  </DesignShell>;
}
