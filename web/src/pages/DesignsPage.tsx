/**
 * Design 列表页：可搜索 / 筛选 / 排序的资产列表，加规格创建入口。
 *
 * 列表只走 IDE v1 契约：游标由服务端签名并绑定 scope、主体、过滤与排序，
 * 所以换任何过滤或排序都必须从第一页重新查询，客户端不能续翻旧游标。
 */
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type {
  IdeDesignClient,
  IdeDesignListQuery,
  IdeDesignSort,
  IdeDesignStatusFilter,
  IdeDesignView,
} from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { NewDesign } from "../components/design/NewDesign";
import { designPageHref } from "../components/design/DesignShell";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useT } from "../i18n/I18nContext";
import "./DesignsPage.css";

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

function text(form: FormData, name: string): string {
  return String(form.get(name) ?? "").trim();
}

export function DesignsPage({ ide, root, canManage }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
}) {
  const [query] = useSearchParams();
  const t = useT();
  const open = query.get("open");
  const destination = open === "canvas" || open === "implementation" ? open : "overview";
  const [filters, setFilters] = useState<IdeDesignListQuery>({ status: "active", sort: "created_at:desc", limit: 20 });
  const [more, setMore] = useState<{ key: string; items: IdeDesignView[]; cursor: string | null } | null>(null);
  const [creating, setCreating] = useState(false);
  const list = useAbortableLoad((signal) => ide.listDesigns(filters, signal), [ide, JSON.stringify(filters)]);
  const catalog = useAbortableLoad((signal) => ide.templates(signal), [ide]);
  const moreAction = useAction();

  const queryKey = JSON.stringify(filters);
  const extra = more?.key === queryKey ? more : null;
  const first = list.data;
  const items = first ? [...first.items, ...(extra?.items ?? [])] : [];
  const nextCursor = extra ? extra.cursor : first?.next_cursor ?? null;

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

  const unconfigured = list.error instanceof ApiError && list.error.code === "CONFIGURATION_ERROR";
  return <section className="stack designs-page">
    <header className="page-heading"><div>
      <h1>{destination === "overview" ? "Designs" : t(destination === "canvas" ? "nav.chooseCanvas" : "nav.choosePhysical")}</h1>
    </div>
    <div className="row wrap">
      <button type="button" className="button button-primary" onClick={() => setCreating(true)} disabled={!canManage}>New design</button>
      <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh</button>
    </div></header>

    <form className="designs-filter-bar" onSubmit={applyFilters} aria-label="Design filters">
      <div className="row wrap">
        <label>Search <input name="q" defaultValue={filters.q ?? ""} maxLength={128} /></label>
        <label>Status <select name="status" defaultValue={filters.status ?? "active"}>
          {STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select></label>
        <label>Sort <select name="sort" defaultValue={filters.sort ?? "created_at:desc"}>
          {SORTS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select></label>
        <button type="submit" className="button" disabled={list.loading}>Apply</button>
      </div>
    </form>

    {unconfigured ? <p role="alert" className="inline-error">
      The server has no cursor signing key (CDA_IDE_CURSOR_KEY), so the design list is refused instead of paging unsigned.
    </p> : <CapabilityNotice error={list.error || moreAction.error} onRetry={list.refresh} capability="Design list" />}
    {list.loading && !first ? <p role="status">Loading designs…</p> : null}
    {list.error && first ? <p role="status" className="muted">Showing the last loaded page. Refresh failed.</p> : null}
    {first ? <section className="designs-registry" aria-label="Design registry">
      <div className="designs-registry-head"><div><h2>Project registry</h2><p className="muted">{items.length} loaded{first.count != null ? ` · ${first.count} total` : ""}</p></div><span className="designs-registry-scope">{filters.status ?? "active"} projects</span></div>
      {!items.length ? <div className="panel designs-empty"><strong>No designs found</strong><p className="muted">Change the search or filters, or start a new design.</p></div> : <div className="designs-table-wrap"><table className="data-table designs-table">
        <thead><tr><th>Design</th><th>Top module</th><th>Head revision</th><th>Status</th><th>Category</th></tr></thead><tbody>{items.map((item) => <tr key={item.design_id}>
          <td><Link className="designs-name" to={designPageHref(root, item.design_id, destination)}>{item.display_name || item.design_key}</Link><code className="designs-key">{item.design_key}</code></td>
          <td><code>{item.top_module || "—"}</code></td><td>{item.head_seq ? <span className="designs-revision">r{item.head_seq}</span> : <span className="muted">No committed revision</span>}</td>
          <td><span className={`design-status design-status-${item.status}`}>{item.status}</span></td><td>{item.metadata?.category || <span className="muted">—</span>}</td>
        </tr>)}</tbody></table></div>}
      {nextCursor ? <div className="designs-table-footer"><button type="button" className="button" onClick={loadMore} disabled={moreAction.busy}>{moreAction.busy ? "Loading…" : "Load more"}</button></div> : null}
    </section> : null}
    {!canManage ? <p role="status">Your role can read designs but cannot create them.</p> : null}
    {creating && canManage && <NewDesign ide={ide} root={root} catalog={catalog} close={() => setCreating(false)} />}
  </section>;
}
