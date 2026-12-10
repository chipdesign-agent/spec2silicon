/**
 * Design 列表页：可搜索 / 筛选 / 排序的资产列表，加三个真实创建入口。
 *
 * 列表只走 IDE v1 契约：游标由服务端签名并绑定 scope、主体、过滤与排序，
 * 所以换任何过滤或排序都必须从第一页重新查询，客户端不能续翻旧游标。
 */
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import type {
  IdeDesignClient,
  IdeDesignListQuery,
  IdeDesignSort,
  IdeDesignStatusFilter,
  IdeDesignView,
} from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { ZipImportPanel } from "../components/design/ZipImportPanel";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";

const SORTS: { value: IdeDesignSort; label: string }[] = [
  { value: "created_at:desc", label: "Newest first" },
  { value: "created_at:asc", label: "Oldest first" },
  { value: "head_seq:desc", label: "Most revisions first" },
  { value: "head_seq:asc", label: "Fewest revisions first" },
];

const STATUSES: { value: IdeDesignStatusFilter; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
  { value: "all", label: "All" },
];

function parseTags(raw: string): string[] {
  return raw.split(",").map((tag) => tag.trim()).filter((tag) => tag !== "");
}

function text(form: FormData, name: string): string {
  return String(form.get(name) ?? "").trim();
}

export function DesignsPage({ ide, root, canManage }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
}) {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<IdeDesignListQuery>({ status: "active", sort: "created_at:desc", limit: 20 });
  const [more, setMore] = useState<{ key: string; items: IdeDesignView[]; cursor: string | null } | null>(null);
  const [templateId, setTemplateId] = useState("");
  const [importTarget, setImportTarget] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const list = useAbortableLoad((signal) => ide.listDesigns(filters, signal), [ide, JSON.stringify(filters)]);
  const catalog = useAbortableLoad((signal) => ide.templates(signal), [ide]);
  const create = useAction();
  const moreAction = useAction();
  const key = useOperationKey();

  const queryKey = JSON.stringify(filters);
  const extra = more?.key === queryKey ? more : null;
  const first = list.data;
  const items = first ? [...first.items, ...(extra?.items ?? [])] : [];
  const nextCursor = extra ? extra.cursor : first?.next_cursor ?? null;
  const template = catalog.data?.items.find((item) => item.template === templateId) ?? null;

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setFilters({
      q: text(form, "q") || undefined,
      status: text(form, "status") as IdeDesignStatusFilter,
      sort: text(form, "sort") as IdeDesignSort,
      limit: 20,
    });
  }

  function loadMore() {
    if (!nextCursor) return;
    void moreAction.perform(() => ide.listDesigns({ ...filters, cursor: nextCursor }), (page) => {
      setMore({ key: queryKey, items: [...(extra?.items ?? []), ...page.items], cursor: page.next_cursor });
    });
  }

  function created(view: IdeDesignView) {
    key.clear();
    setStatus(`Created ${view.design_key}.`);
    navigate(`${root}/designs/${encodeURIComponent(view.design_id)}/overview`);
  }

  function createBlank(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = {
      schema: 1 as const,
      design_key: text(form, "design_key"),
      display_name: text(form, "display_name"),
      mode: "empty" as const,
      top_module: text(form, "top_module"),
      description: text(form, "description"),
      category: text(form, "category"),
      tags: parseTags(text(form, "tags")),
    };
    void create.perform(() => ide.createDesign(body, key.get(JSON.stringify(body))), (result) => created(result.body));
  }

  function createFromTemplate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!templateId) return;
    const form = new FormData(event.currentTarget);
    const body = {
      schema: 1 as const,
      design_key: text(form, "design_key"),
      display_name: text(form, "display_name"),
      mode: "template" as const,
      template: templateId,
      description: text(form, "description"),
    };
    void create.perform(() => ide.createDesign(body, key.get(JSON.stringify(body))), (result) => created(result.body));
  }

  function createForImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = {
      schema: 1 as const,
      design_key: text(form, "design_key"),
      display_name: text(form, "display_name"),
      mode: "empty" as const,
      top_module: text(form, "top_module"),
    };
    void create.perform(() => ide.createDesign(body, key.get(JSON.stringify(body))), (result) => {
      key.clear();
      setImportTarget(result.body.design_id);
      setStatus(`Created ${result.body.design_key}. Upload the archive below to preview it.`);
    });
  }

  const unconfigured = list.error instanceof ApiError && list.error.code === "CONFIGURATION_ERROR";
  return <section className="stack">
    <header className="page-heading"><div>
      <p className="eyebrow">Design assets</p>
      <h1>Designs</h1>
      <p className="muted">Server-side search, filtering and sorting. Pagination uses a signed cursor bound to this query.</p>
    </div>
    <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh designs</button></header>

    <form className="panel stack" onSubmit={applyFilters} aria-label="Design filters">
      <div className="row wrap">
        <label>Search <input name="q" defaultValue={filters.q ?? ""} maxLength={128} /></label>
        <label>Status <select name="status" defaultValue={filters.status ?? "active"}>
          {STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select></label>
        <label>Sort <select name="sort" defaultValue={filters.sort ?? "created_at:desc"}>
          {SORTS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select></label>
        <button type="submit" disabled={list.loading}>Apply filters</button>
      </div>
      <p className="muted">Search matches design key, display name and top module. Changing a filter starts a new signed query.</p>
    </form>

    {unconfigured ? <p role="alert" className="inline-error">
      The server has no cursor signing key (CDA_IDE_CURSOR_KEY), so the design list is refused instead of paging unsigned.
    </p> : <CapabilityNotice error={list.error || moreAction.error} onRetry={list.refresh} capability="Design list" />}
    {list.loading && !first ? <p role="status">Loading designs…</p> : null}
    {list.error && first ? <p role="status" className="muted">Showing the last loaded page. Refresh failed.</p> : null}
    {first ? <>
      <p role="status">{items.length} of {first.count ?? "unknown"} design(s) loaded.</p>
      {!items.length ? <p>No design matches this query.</p> : <ul className="plain-list">{items.map((item) => <li key={item.design_id}>
        <Link to={`${root}/designs/${encodeURIComponent(item.design_id)}/overview`}>{item.display_name || item.design_key}</Link>
        {" · "}<code>{item.design_key}</code>{" · top "}<code>{item.top_module}</code>
        {" · "}{item.head_seq ? `Revision ${item.head_seq}` : "No committed revision"}
        {" · "}{item.status}{item.metadata.category ? ` · ${item.metadata.category}` : ""}
        {item.metadata.tags.length ? ` · tags: ${item.metadata.tags.join(", ")}` : ""}
      </li>)}</ul>}
      {nextCursor ? <button type="button" className="button" onClick={loadMore} disabled={moreAction.busy}>Load more designs</button> : null}
    </> : null}

    {!canManage ? <p role="status">Your role can read designs but cannot create them.</p> : null}
    <CapabilityNotice error={create.error} capability="Design creation" />
    <p role="status">{status}</p>

    <section className="panel stack" aria-labelledby="create-blank">
      <h2 id="create-blank">New blank design</h2>
      <form className="stack" onSubmit={createBlank}>
        <label>Design key <input name="design_key" required maxLength={64} /></label>
        <label>Display name <input name="display_name" maxLength={128} /></label>
        <label>Top module <input name="top_module" required maxLength={64} /></label>
        <label>Description <input name="description" maxLength={2000} /></label>
        <label>Category <input name="category" maxLength={64} /></label>
        <label>Tags (comma separated) <input name="tags" /></label>
        <button disabled={!canManage || create.busy}>Create blank design</button>
      </form>
    </section>

    <section className="panel stack" aria-labelledby="create-template">
      <h2 id="create-template">New design from an approved template</h2>
      <CapabilityNotice error={catalog.error} onRetry={catalog.refresh} capability="Template catalog" />
      {catalog.data ? <form className="stack" onSubmit={createFromTemplate}>
        <label>Template <select value={templateId} onChange={(event) => setTemplateId(event.target.value)} required>
          <option value="">Choose an approved template</option>
          {catalog.data.items.map((item) => <option key={item.template} value={item.template}>
            {item.display_name} ({item.level})
          </option>)}
        </select></label>
        {template ? <dl>
          <dt>Summary</dt><dd>{template.summary}</dd>
          <dt>Top module</dt><dd><code>{template.top_module}</code></dd>
          <dt>Ports</dt><dd>{template.ports.length}</dd>
          <dt>Clock domains</dt><dd>{template.clocks.map((clock) => clock.domain).join(", ")}</dd>
          <dt>Parameters</dt><dd>{template.parameters.map((item) => `${item.name}=${item.value}`).join(", ") || "none"}</dd>
          <dt>Source files</dt><dd>{template.source_files.join(", ")}</dd>
          <dt>Verification package</dt><dd>{template.verification_package}</dd>
          <dt>Spec checksum</dt><dd><code>{template.spec_checksum}</code></dd>
        </dl> : <p>Choose a template to see its registered ports, clocks and source files.</p>}
        <label>Design key <input name="design_key" required maxLength={64} /></label>
        <label>Display name <input name="display_name" maxLength={128} /></label>
        <label>Description <input name="description" maxLength={2000} /></label>
        <button disabled={!canManage || create.busy || !templateId}>Create design from template</button>
      </form> : catalog.loading ? <p role="status">Loading the template catalog…</p> : null}
    </section>

    <section className="panel stack" aria-labelledby="create-import">
      <h2 id="create-import">New design from a ZIP archive</h2>
      <p>An empty design is created first, then the archive is previewed against it before anything is written.</p>
      <form className="stack" onSubmit={createForImport}>
        <label>Design key <input name="design_key" required maxLength={64} /></label>
        <label>Display name <input name="display_name" maxLength={128} /></label>
        <label>Top module <input name="top_module" required maxLength={64} /></label>
        <button disabled={!canManage || create.busy}>Create empty design for import</button>
      </form>
      {importTarget ? <ZipImportPanel ide={ide} designId={importTarget} disabled={!canManage}
        onApplied={() => navigate(`${root}/designs/${encodeURIComponent(importTarget)}/overview`)} /> : null}
    </section>
  </section>;
}
